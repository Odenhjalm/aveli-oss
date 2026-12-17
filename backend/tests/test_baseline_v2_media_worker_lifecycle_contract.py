from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import media_assets as media_assets_repo
from app.utils import media_paths
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated Baseline V2 contract tests")
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


@contextmanager
def _baseline_v2_connection():
    db_name = f"aveli_baseline_v2_media_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
        )

    try:
        with psycopg.connect(
            database_conninfo, autocommit=True, row_factory=dict_row
        ) as conn:
            baseline_v2._replay_v2(conn, profile=baseline_v2.LOCAL_DEV_PROFILE)
            yield conn
    finally:
        drop_scratch_database(admin_conninfo, db_name)


def _insert_media_asset(
    conn: psycopg.Connection,
    *,
    media_id: str,
    media_type: str = "audio",
    purpose: str = "lesson_media",
    original_object_path: str = "courses/course-1/lessons/lesson-1/media/source.wav",
    ingest_format: str = "wav",
    hash_seed: str = "a",
) -> None:
    conn.execute(
        """
        INSERT INTO app.media_assets (
          id,
          media_type,
          purpose,
          original_object_path,
          ingest_format,
          file_size,
          content_hash_algorithm,
          content_hash
        )
        VALUES (
          %s::uuid,
          %s::app.media_type,
          %s::app.media_purpose,
          %s,
          %s,
          4,
          'sha256',
          repeat(%s, 64)
        )
        """,
        (
            media_id,
            media_type,
            purpose,
            original_object_path,
            ingest_format,
            hash_seed,
        ),
    )


def _insert_course_cover_asset(conn: psycopg.Connection, *, media_id: str) -> None:
    conn.execute(
        """
        INSERT INTO app.media_assets (
          id,
          media_type,
          purpose,
          original_object_path,
          ingest_format,
          file_size,
          content_hash_algorithm,
          content_hash
        )
        VALUES (
          %s::uuid,
          'image'::app.media_type,
          'course_cover'::app.media_purpose,
          'media/source/cover/courses/course-1/source.png',
          'png',
          4,
          'sha256',
          repeat('b', 64)
        )
        """,
        (media_id,),
    )


def _transition(
    conn: psycopg.Connection,
    media_id: str,
    state: str,
    *,
    playback_object_path: str | None = None,
    playback_format: str | None = None,
    error_message: str | None = None,
    next_retry_at: datetime | None = None,
) -> dict[str, object]:
    row = conn.execute(
        """
        SELECT *
        FROM app.canonical_worker_transition_media_asset(
          %s::uuid,
          %s::app.media_state,
          %s,
          %s,
          %s,
          %s
        )
        """,
        (
            media_id,
            state,
            playback_object_path,
            playback_format,
            error_message,
            next_retry_at,
        ),
    ).fetchone()
    assert row is not None
    return dict(row)


def _lock_media_asset(conn: psycopg.Connection, media_id: str) -> dict[str, object]:
    row = conn.execute(
        """
        SELECT *
        FROM app.canonical_worker_lock_media_asset_for_processing(%s::uuid)
        """,
        (media_id,),
    ).fetchone()
    assert row is not None
    return dict(row)


def _requeue_failed_media_asset(
    conn: psycopg.Connection,
    media_id: str,
    requeued_at: datetime | None = None,
) -> dict[str, object]:
    if requeued_at is None:
        row = conn.execute(
            """
            SELECT *
            FROM app.canonical_worker_requeue_failed_media_asset(%s::uuid)
            """,
            (media_id,),
        ).fetchone()
        assert row is not None
        return dict(row)
    row = conn.execute(
        """
        SELECT *
        FROM app.canonical_worker_requeue_failed_media_asset(%s::uuid, %s)
        """,
        (media_id, requeued_at),
    ).fetchone()
    assert row is not None
    return dict(row)


def _media_asset_row(conn: psycopg.Connection, media_id: str) -> dict[str, object]:
    row = conn.execute(
        """
        SELECT
          id::text AS id,
          media_type::text AS media_type,
          purpose::text AS purpose,
          state::text AS state,
          playback_object_path,
          playback_format,
          error_message,
          failure_reason,
          failure_timestamp,
          processing_attempts,
          processing_locked_at,
          next_retry_at
        FROM app.media_assets
        WHERE id = %s::uuid
        """,
        (media_id,),
    ).fetchone()
    assert row is not None
    return dict(row)


async def test_media_lifecycle_mutations_are_db_function_owned():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_media_asset(conn, media_id=media_id)

        with pytest.raises(
            psycopg.Error,
            match="media lifecycle fields may be mutated only through the canonical worker context",
        ):
            conn.execute(
                sql.SQL(
                    "UPDATE {} SET state = 'uploaded'::app.media_state WHERE id = %s::uuid"
                ).format(sql.Identifier("app", "media_assets")),
                (media_id,),
            )

        uploaded = _transition(conn, media_id, "uploaded")
        assert str(uploaded["state"]) == "uploaded"

        locked = conn.execute(
            """
            SELECT *
            FROM app.canonical_worker_lock_media_asset_for_processing(%s::uuid)
            """,
            (media_id,),
        ).fetchone()
        assert locked is not None
        assert str(locked["state"]) == "processing"
        assert locked["processing_locked_at"] is not None
        assert int(locked["processing_attempts"]) == 0

        with pytest.raises(
            psycopg.Error,
            match="media lifecycle fields may be mutated only through the canonical worker context",
        ):
            conn.execute(
                sql.SQL(
                    "UPDATE {} SET processing_attempts = processing_attempts + 1 WHERE id = %s::uuid"
                ).format(sql.Identifier("app", "media_assets")),
                (media_id,),
            )

        incremented = conn.execute(
            """
            SELECT *
            FROM app.canonical_worker_increment_media_asset_attempts(%s::uuid)
            """,
            (media_id,),
        ).fetchone()
        assert incremented is not None
        assert int(incremented["processing_attempts"]) == 1

        retry_at = datetime(2026, 4, 19, 12, 0, tzinfo=timezone.utc)
        deferred = conn.execute(
            """
            SELECT *
            FROM app.canonical_worker_defer_media_asset_processing(%s::uuid, %s)
            """,
            (media_id, retry_at),
        ).fetchone()
        assert deferred is not None
        assert deferred["processing_locked_at"] is None
        assert deferred["next_retry_at"] == retry_at

        relocked = conn.execute(
            """
            SELECT *
            FROM app.canonical_worker_lock_media_asset_for_processing(%s::uuid)
            """,
            (media_id,),
        ).fetchone()
        assert relocked is not None
        assert str(relocked["state"]) == "processing"

        with pytest.raises(
            psycopg.Error, match="ready media requires playback_format"
        ):
            _transition(
                conn,
                media_id,
                "ready",
                playback_object_path="media/derived/source.mp3",
                playback_format=None,
            )

        ready = _transition(
            conn,
            media_id,
            "ready",
            playback_object_path="media/derived/source.mp3",
            playback_format="mp3",
        )
        assert str(ready["state"]) == "ready"
        assert ready["playback_object_path"] == "media/derived/source.mp3"
        assert ready["playback_format"] == "mp3"


async def test_worker_stale_lock_release_covers_lesson_media_worker_classes():
    with _baseline_v2_connection() as conn:
        eligible_assets = [
            {
                "media_type": "image",
                "purpose": "lesson_media",
                "original_object_path": "media/source/lessons/lesson-1/image.png",
                "ingest_format": "png",
                "hash_seed": "c",
            },
            {
                "media_type": "video",
                "purpose": "lesson_media",
                "original_object_path": "media/source/lessons/lesson-1/video.mp4",
                "ingest_format": "mp4",
                "hash_seed": "d",
            },
            {
                "media_type": "document",
                "purpose": "lesson_media",
                "original_object_path": "media/source/lessons/lesson-1/document.pdf",
                "ingest_format": "pdf",
                "hash_seed": "e",
            },
        ]
        eligible_ids: list[str] = []
        for asset in eligible_assets:
            media_id = str(uuid4())
            eligible_ids.append(media_id)
            _insert_media_asset(conn, media_id=media_id, **asset)
            _transition(conn, media_id, "uploaded")
            locked = _lock_media_asset(conn, media_id)
            assert locked["processing_locked_at"] is not None

        unsupported_media_id = str(uuid4())
        _insert_media_asset(
            conn,
            media_id=unsupported_media_id,
            media_type="image",
            purpose="home_player_audio",
            original_object_path="media/source/home-player/not-worker-image.png",
            ingest_format="png",
            hash_seed="f",
        )
        _transition(conn, unsupported_media_id, "uploaded")
        unsupported_locked = _lock_media_asset(conn, unsupported_media_id)
        assert unsupported_locked["processing_locked_at"] is not None

        released_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
        released = conn.execute(
            """
            SELECT app.canonical_worker_release_stale_media_asset_locks(%s, %s)
              AS released
            """,
            (1, released_at),
        ).fetchone()
        assert released is not None
        assert released["released"] == len(eligible_ids)

        for media_id in eligible_ids:
            row = _media_asset_row(conn, media_id)
            assert row["state"] == "processing"
            assert row["processing_locked_at"] is None
            assert row["next_retry_at"] == released_at

        unsupported_row = _media_asset_row(conn, unsupported_media_id)
        assert unsupported_row["media_type"] == "image"
        assert unsupported_row["purpose"] == "home_player_audio"
        assert unsupported_row["state"] == "processing"
        assert unsupported_row["processing_locked_at"] is not None
        assert unsupported_row["next_retry_at"] is None


async def test_course_cover_ready_requires_jpg_playback_identity():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_course_cover_asset(conn, media_id=media_id)
        _transition(conn, media_id, "uploaded")
        conn.execute(
            """
            SELECT app.canonical_worker_lock_media_asset_for_processing(%s::uuid)
            """,
            (media_id,),
        )

        with pytest.raises(
            psycopg.Error,
            match="ready media requires playback_format",
        ):
            _transition(
                conn,
                media_id,
                "ready",
                playback_object_path="media/derived/cover/courses/course-1/source.jpg",
                playback_format=None,
            )

        with pytest.raises(
            psycopg.Error,
            match="ready course cover media requires playback_format jpg",
        ):
            _transition(
                conn,
                media_id,
                "ready",
                playback_object_path="media/derived/cover/courses/course-1/source.jpg",
                playback_format="png",
            )

        ready = _transition(
            conn,
            media_id,
            "ready",
            playback_object_path="media/derived/cover/courses/course-1/source.jpg",
            playback_format="jpg",
        )
        assert str(ready["state"]) == "ready"
        assert ready["playback_object_path"] == (
            "media/derived/cover/courses/course-1/source.jpg"
        )
        assert ready["playback_format"] == "jpg"


async def test_ready_transition_enforces_canonical_playback_format_matrix():
    cases = [
        {
            "media_type": "audio",
            "purpose": "lesson_media",
            "original_object_path": "media/source/audio/courses/course-1/lessons/lesson-1/source.wav",
            "ingest_format": "wav",
            "valid_formats": ("mp3",),
            "invalid_format": "wav",
            "invalid_message": "ready audio media requires playback_format mp3",
            "hash_seed": "0",
        },
        {
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "courses/course-1/lessons/lesson-1/video/source.mp4",
            "ingest_format": "mp4",
            "valid_formats": ("hls",),
            "invalid_format": "mov",
            "invalid_message": "unsupported_media_contract",
            "hash_seed": "1",
        },
        {
            "media_type": "document",
            "purpose": "lesson_media",
            "original_object_path": "courses/course-1/lessons/lesson-1/documents/source.pdf",
            "ingest_format": "pdf",
            "valid_formats": ("pdf",),
            "invalid_format": "docx",
            "invalid_message": "ready lesson document media requires playback_format pdf",
            "hash_seed": "2",
        },
        {
            "media_type": "image",
            "purpose": "lesson_media",
            "original_object_path": "lessons/lesson-1/images/source.png",
            "ingest_format": "png",
            "valid_formats": ("jpg", "png"),
            "invalid_format": "webp",
            "invalid_message": "ready lesson image media requires playback_format jpg or png",
            "hash_seed": "3",
        },
        {
            "media_type": "image",
            "purpose": "course_cover",
            "original_object_path": "media/source/cover/courses/course-1/source.png",
            "ingest_format": "png",
            "valid_formats": ("jpg",),
            "invalid_format": "png",
            "invalid_message": "ready course cover media requires playback_format jpg",
            "hash_seed": "4",
        },
        {
            "media_type": "image",
            "purpose": "profile_media",
            "original_object_path": "media/source/profile/user-1/source.png",
            "ingest_format": "png",
            "valid_formats": ("jpg",),
            "invalid_format": "png",
            "invalid_message": "ready profile media image requires playback_format jpg",
            "hash_seed": "5",
        },
    ]

    with _baseline_v2_connection() as conn:
        for case_index, case in enumerate(cases):
            for valid_format in case["valid_formats"]:
                media_id = str(uuid4())
                _insert_media_asset(
                    conn,
                    media_id=media_id,
                    media_type=case["media_type"],
                    purpose=case["purpose"],
                    original_object_path=case["original_object_path"],
                    ingest_format=case["ingest_format"],
                    hash_seed=case["hash_seed"],
                )
                _transition(conn, media_id, "uploaded")
                _lock_media_asset(conn, media_id)

                if case["media_type"] == "video" and valid_format == "hls":
                    playback_object_path = (
                        media_paths.build_media_asset_hls_playlist_object_path(media_id)
                    )
                else:
                    playback_object_path = (
                        f"media/derived/step-5/{case_index}/{media_id}.{valid_format}"
                    )
                media_assets_repo._require_worker_ready_asset(
                    media_id=media_id,
                    asset={
                        "media_type": case["media_type"],
                        "purpose": case["purpose"],
                    },
                    playback_object_path=playback_object_path,
                    playback_format=valid_format,
                )
                ready = _transition(
                    conn,
                    media_id,
                    "ready",
                    playback_object_path=playback_object_path,
                    playback_format=valid_format,
                )
                assert ready["state"] == "ready"
                assert ready["playback_format"] == valid_format

            invalid_media_id = str(uuid4())
            _insert_media_asset(
                conn,
                media_id=invalid_media_id,
                media_type=case["media_type"],
                purpose=case["purpose"],
                original_object_path=case["original_object_path"],
                ingest_format=case["ingest_format"],
                hash_seed=case["hash_seed"],
            )
            _transition(conn, invalid_media_id, "uploaded")
            _lock_media_asset(conn, invalid_media_id)

            invalid_path = (
                f"media/derived/step-5/{case_index}/{invalid_media_id}."
                f"{case['invalid_format']}"
            )
            with pytest.raises(RuntimeError):
                media_assets_repo._require_worker_ready_asset(
                    media_id=invalid_media_id,
                    asset={
                        "media_type": case["media_type"],
                        "purpose": case["purpose"],
                    },
                    playback_object_path=invalid_path,
                    playback_format=case["invalid_format"],
                )
            if case["media_type"] == "video":
                failed = _transition(
                    conn,
                    invalid_media_id,
                    "ready",
                    playback_object_path=invalid_path,
                    playback_format=case["invalid_format"],
                )
                assert failed["state"] == "failed"
                assert failed["error_message"] == "video requires HLS playback"
                assert failed["failure_reason"] == "unsupported_media_contract"
                row = _media_asset_row(conn, invalid_media_id)
                assert row["state"] == "failed"
                assert row["playback_format"] is None
                assert row["failure_reason"] == "unsupported_media_contract"
            else:
                with pytest.raises(psycopg.Error, match=case["invalid_message"]):
                    _transition(
                        conn,
                        invalid_media_id,
                        "ready",
                        playback_object_path=invalid_path,
                        playback_format=case["invalid_format"],
                    )

                row = _media_asset_row(conn, invalid_media_id)
                assert row["state"] == "processing"
                assert row["playback_format"] is None


async def test_lesson_video_mp4_ready_attempt_fails_unsupported_contract():
    media_id = str(uuid4())
    with _baseline_v2_connection() as conn:
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="video",
            purpose="lesson_media",
            original_object_path="courses/course-1/lessons/lesson-1/video/source.mp4",
            ingest_format="mp4",
            hash_seed="7",
        )
        _transition(conn, media_id, "uploaded")
        _lock_media_asset(conn, media_id)

        failed = _transition(
            conn,
            media_id,
            "ready",
            playback_object_path=f"media/{media_id}/playback.mp4",
            playback_format="mp4",
        )

        assert failed["state"] == "failed"
        assert failed["playback_format"] is None
        assert failed["error_message"] == "video requires HLS playback"
        assert failed["failure_reason"] == "unsupported_media_contract"


async def test_ready_format_matrix_rejects_unsupported_ready_combinations():
    media_id = str(uuid4())
    with _baseline_v2_connection() as conn:
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="image",
            purpose="home_player_audio",
            original_object_path="media/source/home-player/not-audio.png",
            ingest_format="png",
            hash_seed="6",
        )
        _transition(conn, media_id, "uploaded")
        _lock_media_asset(conn, media_id)

        with pytest.raises(
            RuntimeError,
            match="unsupported canonical worker ready media purpose",
        ):
            media_assets_repo._require_worker_ready_asset(
                media_id=media_id,
                asset={
                    "media_type": "image",
                    "purpose": "home_player_audio",
                },
                playback_object_path="media/derived/home-player/not-audio.jpg",
                playback_format="jpg",
            )
        with pytest.raises(
            psycopg.Error,
            match="ready media violates canonical playback format matrix",
        ):
            _transition(
                conn,
                media_id,
                "ready",
                playback_object_path="media/derived/home-player/not-audio.jpg",
                playback_format="jpg",
            )

        row = _media_asset_row(conn, media_id)
        assert row["state"] == "processing"
        assert row["playback_format"] is None


async def test_teacher_identity_media_ready_transition_accepts_worker_formats():
    cases = [
        {
            "media_type": "image",
            "original_object_path": "teacher-identities/teacher-1/images/source.png",
            "ingest_format": "png",
            "playback_format": "jpg",
            "playback_object_path": "media/derived/teacher-identity/source.jpg",
            "hash_seed": "7",
        },
        {
            "media_type": "image",
            "original_object_path": "teacher-identities/teacher-1/images/source.png",
            "ingest_format": "png",
            "playback_format": "png",
            "playback_object_path": "media/derived/teacher-identity/source.png",
            "hash_seed": "8",
        },
        {
            "media_type": "video",
            "original_object_path": "teacher-identities/teacher-1/video/source.mp4",
            "ingest_format": "mp4",
            "playback_format": "hls",
            "playback_object_path": None,
            "hash_seed": "9",
        },
        {
            "media_type": "document",
            "original_object_path": "teacher-identities/teacher-1/documents/source.pdf",
            "ingest_format": "pdf",
            "playback_format": "pdf",
            "playback_object_path": "media/derived/teacher-identity/source.pdf",
            "hash_seed": "a",
        },
    ]

    with _baseline_v2_connection() as conn:
        for case in cases:
            media_id = str(uuid4())
            playback_object_path = case["playback_object_path"]
            if case["media_type"] == "video":
                playback_object_path = media_paths.build_media_asset_hls_playlist_object_path(
                    media_id
                )
            assert playback_object_path is not None
            _insert_media_asset(
                conn,
                media_id=media_id,
                media_type=case["media_type"],
                purpose="teacher_identity_media",
                original_object_path=case["original_object_path"],
                ingest_format=case["ingest_format"],
                hash_seed=case["hash_seed"],
            )
            _transition(conn, media_id, "uploaded")
            _lock_media_asset(conn, media_id)

            media_assets_repo._require_worker_ready_asset(
                media_id=media_id,
                asset={
                    "media_type": case["media_type"],
                    "purpose": "teacher_identity_media",
                },
                playback_object_path=playback_object_path,
                playback_format=case["playback_format"],
            )
            ready = _transition(
                conn,
                media_id,
                "ready",
                playback_object_path=playback_object_path,
                playback_format=case["playback_format"],
            )

            assert ready["state"] == "ready"
            assert ready["playback_format"] == case["playback_format"]


async def test_ready_format_matrix_check_blocks_direct_ready_bypass():
    media_id = str(uuid4())
    with _baseline_v2_connection() as conn:
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="video",
            purpose="lesson_media",
            original_object_path="courses/course-1/lessons/lesson-1/video/source.mp4",
            ingest_format="mp4",
            hash_seed="7",
        )

        conn.execute(
            "select pg_catalog.set_config('app.canonical_worker_function_context', 'on', false)"
        )
        try:
            with pytest.raises(
                psycopg.Error,
                match="media_assets_ready_canonical_format_matrix_check",
            ):
                conn.execute(
                    """
                    update app.media_assets
                       set state = 'ready'::app.media_state,
                           playback_object_path = 'media/derived/video/source.mov',
                           playback_format = 'mov'
                     where id = %s::uuid
                    """,
                    (media_id,),
                )
        finally:
            conn.execute(
                "select pg_catalog.set_config('app.canonical_worker_function_context', 'off', false)"
            )

        row = _media_asset_row(conn, media_id)
        assert row["state"] == "pending_upload"
        assert row["playback_format"] is None


async def test_media_worker_failed_transition_carries_error_and_retry():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_media_asset(conn, media_id=media_id)
        _transition(conn, media_id, "uploaded")
        conn.execute(
            """
            SELECT app.canonical_worker_lock_media_asset_for_processing(%s::uuid)
            """,
            (media_id,),
        )

        retry_at = datetime(2026, 4, 19, 12, 5, tzinfo=timezone.utc)
        failed = _transition(
            conn,
            media_id,
            "failed",
            error_message="source missing",
            next_retry_at=retry_at,
        )

        assert str(failed["state"]) == "failed"
        assert failed["error_message"] == "source missing"
        assert failed["failure_reason"] == "source missing"
        assert failed["failure_timestamp"] is not None
        assert failed["next_retry_at"] == retry_at
        assert failed["processing_locked_at"] is None


async def test_failed_lesson_video_requeue_resets_for_hls_worker_retry():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="video",
            purpose="lesson_media",
            original_object_path="media/source/lesson-video/source.mp4",
            ingest_format="mp4",
        )
        _transition(conn, media_id, "uploaded")
        _lock_media_asset(conn, media_id)
        conn.execute(
            """
            SELECT app.canonical_worker_increment_media_asset_attempts(%s::uuid)
            """,
            (media_id,),
        )
        _transition(conn, media_id, "failed", error_message="upload signing failed")

        with pytest.raises(
            psycopg.Error,
            match="media lifecycle fields may be mutated only through the canonical worker context",
        ):
            conn.execute(
                sql.SQL(
                    "UPDATE {} SET state = 'uploaded'::app.media_state WHERE id = %s::uuid"
                ).format(sql.Identifier("app", "media_assets")),
                (media_id,),
            )

        requeued_at = datetime(2026, 4, 19, 12, 10, tzinfo=timezone.utc)
        requeued = _requeue_failed_media_asset(conn, media_id, requeued_at)

        assert str(requeued["id"]) == media_id
        assert requeued["state"] == "processing"
        assert requeued["playback_object_path"] is None
        assert requeued["playback_format"] is None
        assert requeued["error_message"] is None
        assert requeued["failure_reason"] is None
        assert requeued["failure_timestamp"] is None
        assert int(requeued["processing_attempts"]) == 0
        assert requeued["processing_locked_at"] is None
        assert requeued["next_retry_at"] == requeued_at

        locked = _lock_media_asset(conn, media_id)
        assert locked["state"] == "processing"
        assert locked["processing_locked_at"] is not None

        ready = _transition(
            conn,
            media_id,
            "ready",
            playback_object_path=(
                media_paths.build_media_asset_hls_playlist_object_path(media_id)
            ),
            playback_format="hls",
        )
        assert ready["state"] == "ready"
        assert ready["playback_format"] == "hls"


async def test_failed_lesson_video_retry_can_fail_again():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="video",
            purpose="lesson_media",
            original_object_path="media/source/lesson-video/source.mp4",
            ingest_format="mp4",
        )
        _transition(conn, media_id, "uploaded")
        _lock_media_asset(conn, media_id)
        _transition(
            conn,
            media_id,
            "failed",
            error_message="video requires HLS playback",
        )

        requeued = _requeue_failed_media_asset(conn, media_id)
        assert requeued["state"] == "processing"
        assert requeued["failure_reason"] is None

        _lock_media_asset(conn, media_id)
        failed_again = _transition(
            conn,
            media_id,
            "failed",
            error_message="video requires HLS playback",
        )
        assert failed_again["state"] == "failed"
        assert failed_again["error_message"] == "video requires HLS playback"
        assert failed_again["failure_reason"] == "video requires HLS playback"


async def test_failed_m4a_audio_requeue_resets_for_worker_retry():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="audio",
            purpose="home_player_audio",
            original_object_path="media/source/audio/home/source.m4a",
            ingest_format="m4a",
        )
        _transition(conn, media_id, "uploaded")
        _lock_media_asset(conn, media_id)
        conn.execute(
            """
            SELECT app.canonical_worker_increment_media_asset_attempts(%s::uuid)
            """,
            (media_id,),
        )
        _transition(conn, media_id, "failed", error_message="unsupported audio")

        requeued_at = datetime(2026, 4, 19, 12, 10, tzinfo=timezone.utc)
        requeued = _requeue_failed_media_asset(conn, media_id, requeued_at)

        assert str(requeued["id"]) == media_id
        assert requeued["state"] == "processing"
        assert requeued["playback_object_path"] is None
        assert requeued["playback_format"] is None
        assert requeued["error_message"] is None
        assert requeued["failure_reason"] is None
        assert requeued["failure_timestamp"] is None
        assert int(requeued["processing_attempts"]) == 0
        assert requeued["processing_locked_at"] is None
        assert requeued["next_retry_at"] == requeued_at


async def test_lesson_video_retry_blocks_ready_media():
    with _baseline_v2_connection() as conn:
        media_id = str(uuid4())
        _insert_media_asset(
            conn,
            media_id=media_id,
            media_type="video",
            purpose="lesson_media",
            original_object_path="media/source/lesson-video/source.mp4",
            ingest_format="mp4",
        )
        _transition(conn, media_id, "uploaded")
        _lock_media_asset(conn, media_id)
        ready = _transition(
            conn,
            media_id,
            "ready",
            playback_object_path=(
                media_paths.build_media_asset_hls_playlist_object_path(media_id)
            ),
            playback_format="hls",
        )
        assert ready["state"] == "ready"

        with pytest.raises(psycopg.Error, match="ready media retry is not allowed"):
            _requeue_failed_media_asset(conn, media_id)

        row = _media_asset_row(conn, media_id)
        assert row["state"] == "ready"
        assert row["playback_format"] == "hls"


async def test_failed_requeue_does_not_apply_to_image_or_non_m4a_audio_media():
    with _baseline_v2_connection() as conn:
        for media_type, ingest_format in (("image", "png"), ("audio", "wav")):
            media_id = str(uuid4())
            _insert_media_asset(
                conn,
                media_id=media_id,
                media_type=media_type,
                purpose="lesson_media",
                original_object_path=f"media/source/{media_type}/source.{ingest_format}",
                ingest_format=ingest_format,
            )
            _transition(conn, media_id, "uploaded")
            _lock_media_asset(conn, media_id)
            _transition(conn, media_id, "failed", error_message="failed once")

            with pytest.raises(
                psycopg.Error,
                match="failed m4a audio media",
            ):
                _requeue_failed_media_asset(conn, media_id)

            row = _media_asset_row(conn, media_id)
            assert row["state"] == "failed"
            assert row["failure_reason"] == "failed once"
