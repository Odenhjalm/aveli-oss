from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import schemas
from app.services import (
    classroom_course_material_service,
    classroom_projection_service,
)


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
MATERIAL_ID = "33333333-3333-3333-3333-333333333333"
VERSION_ID = "44444444-4444-4444-4444-444444444444"
MEDIA_ASSET_ID = "55555555-5555-5555-5555-555555555555"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
PUBLISHED_AT = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)


class _FakeConnection:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConnection:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakePool:
    def __init__(self, conn: _FakeConnection) -> None:
        self.conn = conn

    def connection(self) -> _FakeConnectionContext:
        return _FakeConnectionContext(self.conn)


def _access_evaluation(
    *,
    allowed: bool = True,
    role: str = "learner",
    authority_source: str = "course_access",
) -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom={
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        access=schemas.ClassroomAccessDecision(
            allowed=allowed,
            role=role if allowed else None,
            reason_code=(
                "teacher_course_family_owner"
                if role == "teacher"
                else "learner_authorized_course"
            )
            if allowed
            else "no_authorized_courses",
            authority_source=authority_source,
        ),
        authorized_courses=[],
    )


def _material_row(
    *,
    material_id: str = MATERIAL_ID,
    version_id: str = VERSION_ID,
    material_version: int = 1,
    title: str = "Workbook",
    opened: bool = False,
) -> dict[str, object]:
    return {
        "material_id": material_id,
        "version_id": version_id,
        "classroom_id": CLASSROOM_ID,
        "material_version": material_version,
        "title": title,
        "description": "Practice pages",
        "group_label": "Week 1",
        "display_order": 2,
        "visibility": "visible",
        "publication_status": "published",
        "media_asset_id": MEDIA_ASSET_ID,
        "published_by_subject_id": TEACHER_ID,
        "published_at": PUBLISHED_AT,
        "media_type": "document",
        "media_purpose": "classroom_course_material",
        "media_state": "uploaded",
        "original_filename": "workbook.pdf",
        "original_object_path": "teacher/classroom/workbook.pdf",
        "opened_at": PUBLISHED_AT if opened else None,
    }


def _teacher_media_asset(
    *,
    purpose: str = "classroom_course_material",
    owner_user_id: str = TEACHER_ID,
    state: str = "uploaded",
) -> dict[str, object]:
    return {
        "id": MEDIA_ASSET_ID,
        "media_type": "document",
        "purpose": purpose,
        "state": state,
        "owner_user_id": owner_user_id,
        "original_filename": "workbook.pdf",
        "original_object_path": "teacher/classroom/workbook.pdf",
    }


async def test_course_material_empty_projection_is_backend_owned(
    monkeypatch,
    caplog,
) -> None:
    async def fake_list_current_materials_for_classroom(
        *,
        classroom_id: str,
        subject_id: str,
    ):
        assert (classroom_id, subject_id) == (CLASSROOM_ID, LEARNER_ID)
        return []

    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_current_materials_for_classroom",
        fake_list_current_materials_for_classroom,
    )
    caplog.set_level("INFO", logger=classroom_course_material_service.logger.name)

    projection = await classroom_course_material_service.read_course_material_projection(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
    )

    assert projection == schemas.ClassroomCourseMaterialProjection(
        state="empty",
        visibility="visible",
        reason_code="course_material_empty",
        items=[],
        unread_count=0,
    )
    events = [
        record.classroom_course_material
        for record in caplog.records
        if hasattr(record, "classroom_course_material")
    ]
    assert {
        "material_list_requested",
        "authority_source_selected",
        "teacher_material_resolved",
        "projection_complete",
    }.issubset({event["event_type"] for event in events})
    assert all(event["frontend_authority"] is False for event in events)
    assert all(event["lesson_authority_duplicated"] is False for event in events)
    assert all(event["raw_storage_url_exposed"] is False for event in events)
    assert all(event["provider_url_exposed"] is False for event in events)


async def test_course_material_projection_is_download_only_and_version_aware(
    monkeypatch,
) -> None:
    async def fake_list_current_materials_for_classroom(**kwargs):  # noqa: ANN003
        return [
            _material_row(
                material_id=MATERIAL_ID,
                version_id=VERSION_ID,
                material_version=2,
                opened=False,
            ),
            _material_row(
                material_id="33333333-3333-3333-3333-333333333334",
                version_id="44444444-4444-4444-4444-444444444445",
                material_version=1,
                title="Meditation audio",
                opened=True,
            ),
        ]

    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_current_materials_for_classroom",
        fake_list_current_materials_for_classroom,
    )

    projection = await classroom_course_material_service.read_course_material_projection(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
    )

    assert projection.state == "available"
    assert projection.unread_count == 1
    assert [item.effective_version for item in projection.items] == [2, 1]
    assert [item.unread for item in projection.items] == [True, False]
    assert all(
        str(item.download_endpoint).startswith(f"/classrooms/{CLASSROOM_ID}/")
        for item in projection.items
    )
    assert "storage" not in str(projection.model_dump()).lower()
    assert "supabase" not in str(projection.model_dump()).lower()
    assert "http" not in str(projection.model_dump()).lower()


async def test_course_material_read_requires_classroom_access(monkeypatch) -> None:
    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            LEARNER_ID,
            "learner",
            True,
        )
        return _access_evaluation(allowed=False)

    async def forbidden_list(**kwargs):  # noqa: ANN003
        raise AssertionError("Course Material must not load when access is denied")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_current_materials_for_classroom",
        forbidden_list,
    )

    projection = await classroom_course_material_service.read_course_material_for_subject(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert projection is None


async def test_teacher_publication_requires_teacher_rights_and_appends_version(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    append_calls: list[tuple[str, str, str]] = []

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            TEACHER_ID,
            "teacher",
            True,
        )
        return _access_evaluation(
            allowed=True,
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        )

    async def fake_get_media_asset_access(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return _teacher_media_asset()

    async def fake_append_material_version(
        *,
        classroom_id: str,
        material_id: str | None,
        title: str,
        description: str | None,
        group_label: str | None,
        display_order: int,
        visibility: str,
        media_asset_id: str,
        published_by_subject_id: str,
        conn,
    ):
        append_calls.append((title, visibility, media_asset_id))
        return {
            "material_id": MATERIAL_ID,
            "version_id": VERSION_ID,
            "classroom_id": classroom_id,
            "material_version": 1,
            "title": title,
            "description": description,
            "group_label": group_label,
            "display_order": display_order,
            "visibility": visibility,
            "publication_status": "published",
            "media_asset_id": media_asset_id,
            "published_by_subject_id": published_by_subject_id,
            "published_at": PUBLISHED_AT,
        }

    async def fake_list_current_materials_for_classroom(**kwargs):  # noqa: ANN003
        return [_material_row()]

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.media_assets_repo,
        "get_media_asset_access",
        fake_get_media_asset_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "append_material_version",
        fake_append_material_version,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_current_materials_for_classroom",
        fake_list_current_materials_for_classroom,
    )
    monkeypatch.setattr(classroom_course_material_service, "pool", _FakePool(conn))

    response = await classroom_course_material_service.publish_course_material(
        CLASSROOM_ID,
        schemas.StudioCourseMaterialPublishRequest(
            title="  Workbook  ",
            description="  Practice pages  ",
            group_label="  Week 1  ",
            display_order=2,
            media_asset_id=MEDIA_ASSET_ID,
        ),
        teacher_id=TEACHER_ID,
    )

    assert append_calls == [("Workbook", "visible", MEDIA_ASSET_ID)]
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert response.course_material.state == "available"


async def test_learner_cannot_publish_course_material(monkeypatch) -> None:
    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        assert args == (CLASSROOM_ID,)
        return _access_evaluation(allowed=True, role="learner")

    async def forbidden_media_lookup(media_asset_id: str):
        raise AssertionError("Learners must not reach media publication")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.media_assets_repo,
        "get_media_asset_access",
        forbidden_media_lookup,
    )

    with pytest.raises(classroom_course_material_service.CourseMaterialForbiddenError):
        await classroom_course_material_service.publish_course_material(
            CLASSROOM_ID,
            schemas.StudioCourseMaterialPublishRequest(
                title="Workbook",
                media_asset_id=MEDIA_ASSET_ID,
            ),
            teacher_id=LEARNER_ID,
        )


async def test_lesson_media_cannot_be_published_as_classroom_source_truth(
    monkeypatch,
) -> None:
    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        assert args == (CLASSROOM_ID,)
        return _access_evaluation(
            allowed=True,
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        )

    async def fake_get_media_asset_access(media_asset_id: str):
        return _teacher_media_asset(purpose="lesson_media")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.media_assets_repo,
        "get_media_asset_access",
        fake_get_media_asset_access,
    )

    with pytest.raises(classroom_course_material_service.CourseMaterialConflictError):
        await classroom_course_material_service.publish_course_material(
            CLASSROOM_ID,
            schemas.StudioCourseMaterialPublishRequest(
                title="Lesson handout",
                media_asset_id=MEDIA_ASSET_ID,
            ),
            teacher_id=TEACHER_ID,
        )


async def test_download_authorization_signing_and_opened_state(monkeypatch) -> None:
    conn = _FakeConnection()
    opened_calls: list[tuple[str, str, str]] = []
    signed_calls: list[tuple[str, int, str | None, bool]] = []

    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        assert args == (CLASSROOM_ID,)
        return _access_evaluation(allowed=True, role="learner")

    async def fake_get_current_material_for_download(
        *,
        classroom_id: str,
        material_id: str,
    ):
        assert (classroom_id, material_id) == (CLASSROOM_ID, MATERIAL_ID)
        row = _material_row()
        row["owner_user_id"] = TEACHER_ID
        row["playback_object_path"] = None
        row["playback_format"] = None
        return row

    async def fake_mark_material_version_opened(
        *,
        material_id: str,
        version_id: str,
        subject_id: str,
        conn,
    ):
        opened_calls.append((material_id, version_id, subject_id))
        return {
            "material_id": material_id,
            "version_id": version_id,
            "subject_id": subject_id,
            "opened_at": PUBLISHED_AT,
            "updated_at": PUBLISHED_AT,
        }

    class FakeStorageClient:
        async def get_presigned_url(
            self,
            path: str,
            ttl: int,
            filename: str | None = None,
            *,
            download: bool = True,
        ):
            signed_calls.append((path, ttl, filename, download))
            return classroom_course_material_service.storage_service.PresignedUrl(
                url="https://internal-storage.example/signed",
                expires_in=ttl,
                headers={"Content-Disposition": "attachment"},
            )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "get_current_material_for_download",
        fake_get_current_material_for_download,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "mark_material_version_opened",
        fake_mark_material_version_opened,
    )
    monkeypatch.setattr(
        classroom_course_material_service.storage_service,
        "get_storage_service",
        lambda bucket: FakeStorageClient(),
    )
    monkeypatch.setattr(classroom_course_material_service, "pool", _FakePool(conn))

    authorization = (
        await classroom_course_material_service.authorize_course_material_download(
            CLASSROOM_ID,
            MATERIAL_ID,
            user_id=LEARNER_ID,
            subject_role="learner",
        )
    )
    assert authorization.storage_path == "teacher/classroom/workbook.pdf"
    assert authorization.filename == "workbook.pdf"

    presigned = await classroom_course_material_service.sign_course_material_download(
        authorization
    )
    assert presigned.url.startswith("https://internal-storage.example")
    await classroom_course_material_service.record_course_material_download_initiated(
        authorization,
        user_id=LEARNER_ID,
    )

    assert signed_calls == [
        ("teacher/classroom/workbook.pdf", presigned.expires_in, "workbook.pdf", True)
    ]
    assert opened_calls == [(MATERIAL_ID, VERSION_ID, LEARNER_ID)]
    assert conn.commits == 1


def test_phase8_service_does_not_duplicate_lesson_authority() -> None:
    source = Path(classroom_course_material_service.__file__).read_text(
        encoding="utf-8"
    )

    assert "lesson_progression" not in source
    assert "lesson_completion" not in source
    assert "lesson_exercise" not in source
