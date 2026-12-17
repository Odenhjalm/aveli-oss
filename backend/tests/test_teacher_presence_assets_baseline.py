from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest

from app.repositories import media_assets as media_assets_repo
from app.repositories import teacher_presence_assets as presence_assets_repo
from app.services import teacher_presence_assets_service
from backend.tests.test_baseline_v2_lesson_exercise_substrate import (
    _baseline_v2_connection,
    _insert_auth_subject,
)
from backend.bootstrap import baseline_v2


def _insert_presence_media(conn: psycopg.Connection, *, teacher_id: str) -> str:
    media_id = str(uuid4())
    conn.execute(
        """
        insert into app.media_assets (
          id,
          media_type,
          purpose,
          original_object_path,
          ingest_format,
          owner_user_id
        )
        values (
          %s::uuid,
          'image'::app.media_type,
          'teacher_presence_asset',
          %s,
          'jpeg',
          %s::uuid
        )
        """,
        (media_id, f"media/{media_id}/source", teacher_id),
    )
    return media_id


def _transition(
    conn: psycopg.Connection,
    media_id: str,
    state: str,
    *,
    playback_object_path: str | None = None,
    playback_format: str | None = None,
) -> None:
    conn.execute(
        """
        select app.canonical_worker_transition_media_asset(
          %s::uuid,
          %s::app.media_state,
          %s,
          %s,
          null,
          null
        )
        """,
        (media_id, state, playback_object_path, playback_format),
    )


class _SyncBackedAsyncCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self._cursor.close()
        return False

    async def execute(self, query, params=None):
        if params is None:
            self._cursor.execute(query)
            return
        self._cursor.execute(query, params)

    async def fetchone(self):
        return self._cursor.fetchone()

    async def fetchall(self):
        return self._cursor.fetchall()


class _SyncBackedAsyncConnection:
    def __init__(self, conn: psycopg.Connection):
        self._conn = conn

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def cursor(self, *args, **kwargs):
        return _SyncBackedAsyncCursor(self._conn.cursor(*args, **kwargs))

    async def commit(self):
        self._conn.commit()

    async def rollback(self):
        self._conn.rollback()


class _SyncBackedAsyncPool:
    def __init__(self, conn: psycopg.Connection):
        self._conn = conn

    def connection(self):
        return _SyncBackedAsyncConnection(self._conn)


@pytest.mark.anyio("asyncio")
async def test_uploaded_teacher_presence_asset_is_locked_by_worker_candidate_selection(
    monkeypatch,
) -> None:
    with _baseline_v2_connection() as conn:
        baseline_v2._replay_v2(conn, profile=baseline_v2.LOCAL_DEV_PROFILE)
        teacher_id = str(uuid4())
        _insert_auth_subject(conn, teacher_id, role="teacher")
        media_id = _insert_presence_media(conn, teacher_id=teacher_id)
        _transition(conn, media_id, "uploaded")

        monkeypatch.setattr(media_assets_repo, "pool", _SyncBackedAsyncPool(conn))
        monkeypatch.setattr(
            media_assets_repo,
            "_media_processing_queue_supported_cache",
            None,
        )

        locked = await media_assets_repo.fetch_and_lock_pending_media_assets(
            limit=5,
            max_attempts=3,
        )

        assert [str(row["id"]) for row in locked] == [media_id]
        assert locked[0]["media_type"] == "image"
        assert locked[0]["purpose"] == "teacher_presence_asset"
        assert locked[0]["state"] == "processing"

        row = conn.execute(
            """
            select
              state::text,
              processing_locked_at is not null as locked_for_processing
            from app.media_assets
            where id = %s::uuid
            """,
            (media_id,),
        ).fetchone()
        assert row == ("processing", True)


@pytest.mark.anyio("asyncio")
async def test_presence_library_becomes_available_after_media_ready_and_selection_gates(
    monkeypatch,
) -> None:
    with _baseline_v2_connection() as conn:
        baseline_v2._replay_v2(conn, profile=baseline_v2.LOCAL_DEV_PROFILE)
        teacher_id = str(uuid4())
        _insert_auth_subject(conn, teacher_id, role="teacher")
        media_id = _insert_presence_media(conn, teacher_id=teacher_id)
        conn.execute(
            """
            insert into app.teacher_presence_asset_libraries (teacher_id)
            values (%s::uuid)
            """,
            (teacher_id,),
        )
        asset_id = conn.execute(
            """
            insert into app.teacher_presence_assets (teacher_id, media_asset_id)
            values (%s::uuid, %s::uuid)
            returning id::text
            """,
            (teacher_id, media_id),
        ).fetchone()[0]

        pool = _SyncBackedAsyncPool(conn)
        monkeypatch.setattr(presence_assets_repo, "pool", pool)

        with pytest.raises(
            teacher_presence_assets_service.TeacherPresenceAssetError
        ) as not_ready:
            await teacher_presence_assets_service.select_asset(
                teacher_id=teacher_id,
                presence_asset_id=asset_id,
            )
        assert not_ready.value.code == "presence_asset_not_available"

        before_ready = await teacher_presence_assets_service.read_library(
            teacher_id=teacher_id,
            actor_subject_id=teacher_id,
        )
        assert before_ready["assets"][0]["presence_asset_id"] == asset_id
        assert before_ready["assets"][0]["library_status"] == "pending_media"
        assert before_ready["assets"][0]["ready_for_activation"] is False

        _transition(conn, media_id, "uploaded")
        _transition(conn, media_id, "processing")
        _transition(
            conn,
            media_id,
            "ready",
            playback_object_path=f"media/{media_id}/playback.jpg",
            playback_format="jpg",
        )

        after_ready = await teacher_presence_assets_service.read_library(
            teacher_id=teacher_id,
            actor_subject_id=teacher_id,
        )
        assert after_ready["assets"][0]["presence_asset_id"] == asset_id
        assert after_ready["assets"][0]["library_status"] == "available"
        assert after_ready["assets"][0]["ready_for_activation"] is True
        assert after_ready["assets"][0]["render_url"] == (
            f"/api/teacher-presence/assets/{asset_id}/render"
        )

        selected = await teacher_presence_assets_service.select_asset(
            teacher_id=teacher_id,
            presence_asset_id=asset_id,
        )
        assert selected["selection"]["presence_asset_id"] == asset_id
        assert selected["selection"]["preview"]["preview_kind"] == "selected"


def test_teacher_presence_asset_domain_activation_and_projection_boundaries() -> None:
    with _baseline_v2_connection() as conn:
        baseline_v2._replay_v2(conn, profile=baseline_v2.LOCAL_DEV_PROFILE)
        teacher_id = str(uuid4())
        _insert_auth_subject(conn, teacher_id, role="teacher")

        forbidden_columns = conn.execute(
            """
            select table_name, column_name
            from information_schema.columns
            where table_schema = 'app'
              and table_name like 'teacher_presence%'
              and (
                column_name ilike '%storage%'
                or column_name ilike '%bucket%'
                or column_name ilike '%object_path%'
                or column_name ilike '%signed%'
                or column_name ilike '%upload_endpoint%'
                or column_name ilike '%playback%'
              )
            order by table_name, column_name
            """
        ).fetchall()
        assert forbidden_columns == []

        media_id = _insert_presence_media(conn, teacher_id=teacher_id)
        conn.execute(
            """
            insert into app.teacher_presence_asset_libraries (teacher_id)
            values (%s::uuid)
            """,
            (teacher_id,),
        )
        asset_id = conn.execute(
            """
            insert into app.teacher_presence_assets (teacher_id, media_asset_id)
            values (%s::uuid, %s::uuid)
            returning id::text
            """,
            (teacher_id, media_id),
        ).fetchone()[0]

        assert (
            conn.execute(
                """
                select count(*)
                from app.teacher_presence_active_states
                where teacher_id = %s::uuid
                """,
                (teacher_id,),
            ).fetchone()[0]
            == 0
        )

        _transition(conn, media_id, "uploaded")
        _transition(conn, media_id, "processing")
        _transition(
            conn,
            media_id,
            "ready",
            playback_object_path=f"media/{media_id}/playback.jpg",
            playback_format="jpg",
        )
        conn.execute(
            """
            update app.teacher_presence_assets
            set library_status = 'available'::app.teacher_presence_asset_status
            where id = %s::uuid
            """,
            (asset_id,),
        )
        conn.execute(
            """
            insert into app.teacher_presence_asset_selections (
              teacher_id,
              presence_asset_id,
              selected_by_subject_id
            )
            values (%s::uuid, %s::uuid, %s::uuid)
            """,
            (teacher_id, asset_id, teacher_id),
        )

        assert (
            conn.execute(
                """
                select count(*)
                from app.teacher_presence_active_states
                where teacher_id = %s::uuid
                """,
                (teacher_id,),
            ).fetchone()[0]
            == 0
        )

        activation = conn.execute(
            """
            insert into app.teacher_presence_asset_activation_history (
              teacher_id,
              activation_version,
              presence_mode,
              presence_asset_id,
              presence_asset_version,
              activated_by_subject_id
            )
            values (
              %s::uuid,
              1,
              'background'::app.teacher_presence_mode,
              %s::uuid,
              1,
              %s::uuid
            )
            returning id::text, activated_at
            """,
            (teacher_id, asset_id, teacher_id),
        ).fetchone()
        conn.execute(
            """
            insert into app.teacher_presence_active_states (
              teacher_id,
              current_presence_mode,
              current_presence_asset_id,
              activation_version,
              activation_history_id,
              activated_at
            )
            values (
              %s::uuid,
              'background'::app.teacher_presence_mode,
              %s::uuid,
              1,
              %s::uuid,
              %s
            )
            """,
            (teacher_id, asset_id, activation[0], activation[1]),
        )

        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with conn.transaction():
                conn.execute(
                    """
                    delete from app.media_assets
                    where id = %s::uuid
                    """,
                    (media_id,),
                )

        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                """
                update app.teacher_presence_asset_activation_history
                set audit_reason = 'rewritten'
                where id = %s::uuid
                """,
                (activation[0],),
            )


def test_teacher_presence_media_purpose_is_image_only() -> None:
    with _baseline_v2_connection() as conn:
        baseline_v2._replay_v2(conn, profile=baseline_v2.LOCAL_DEV_PROFILE)
        teacher_id = str(uuid4())
        _insert_auth_subject(conn, teacher_id, role="teacher")

        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                """
                insert into app.media_assets (
                  id,
                  media_type,
                  purpose,
                  original_object_path,
                  ingest_format,
                  owner_user_id
                )
                values (
                  %s::uuid,
                  'video'::app.media_type,
                  'teacher_presence_asset',
                  'media/presence-video/source',
                  'mp4',
                  %s::uuid
                )
                """,
                (str(uuid4()), teacher_id),
            )
