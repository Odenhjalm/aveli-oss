from __future__ import annotations

from datetime import datetime, timezone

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
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
PUBLISHED_AT = datetime(2026, 7, 2, 10, 0, tzinfo=timezone.utc)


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


def _teacher_access() -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom={
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        access=schemas.ClassroomAccessDecision(
            allowed=True,
            role="teacher",
            reason_code="teacher_course_family_owner",
            authority_source="teacher_rights_course_family_ownership",
        ),
        authorized_courses=[],
    )


def _teacher_material_row(
    *,
    material_id: str = MATERIAL_ID,
    version_id: str = VERSION_ID,
    title: str = "Current handout",
    visibility: str = "visible",
    material_status: str = "active",
    material_version: int = 1,
) -> dict[str, object]:
    return {
        "material_id": material_id,
        "material_status": material_status,
        "version_id": version_id,
        "classroom_id": CLASSROOM_ID,
        "material_version": material_version,
        "title": title,
        "description": "A practice sheet",
        "group_label": "Week 1",
        "display_order": 1,
        "visibility": visibility,
        "publication_status": "published",
        "media_asset_id": MEDIA_ASSET_ID,
        "published_by_subject_id": TEACHER_ID,
        "published_at": PUBLISHED_AT,
        "media_type": "document",
        "media_purpose": "classroom_course_material",
        "media_state": "uploaded",
        "original_filename": "handout.pdf",
        "original_object_path": "media/source/handout.pdf",
    }


async def test_teacher_course_material_upload_target_uses_backend_media_authority(
    monkeypatch,
) -> None:
    created: list[dict[str, object]] = []

    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        assert args == (CLASSROOM_ID,)
        return _teacher_access()

    async def fake_create_media_asset(**kwargs):  # noqa: ANN003
        created.append(dict(kwargs))
        return {
            "id": kwargs["media_asset_id"],
            "media_type": kwargs["media_type"],
            "purpose": kwargs["purpose"],
            "state": kwargs["state"],
        }

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.media_assets_repo,
        "create_media_asset",
        fake_create_media_asset,
    )

    response = (
        await classroom_course_material_service.create_course_material_upload_target(
            CLASSROOM_ID,
            schemas.StudioCourseMaterialUploadUrlRequest(
                media_type="document",
                filename="handout.pdf",
                mime_type="application/pdf",
                size_bytes=1024,
            ),
            teacher_id=TEACHER_ID,
        )
    )

    assert created[0]["purpose"] == "classroom_course_material"
    assert created[0]["owner_user_id"] == TEACHER_ID
    assert created[0]["state"] == "pending_upload"
    assert response.upload_endpoint.startswith("/api/media-assets/")
    assert response.completion_endpoint.startswith("/api/media-assets/")
    serialized = response.model_dump_json().lower()
    assert "storage" not in serialized
    assert "provider" not in serialized


async def test_teacher_course_material_projection_includes_hidden_and_archived(
    monkeypatch,
) -> None:
    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        return _teacher_access()

    async def fake_list_teacher_materials_for_classroom(**kwargs):  # noqa: ANN003
        assert kwargs == {"classroom_id": CLASSROOM_ID}
        return [
            _teacher_material_row(),
            _teacher_material_row(
                material_id="66666666-6666-6666-6666-666666666666",
                version_id="77777777-7777-7777-7777-777777777777",
                title="Hidden handout",
                visibility="hidden",
                material_status="archived",
                material_version=2,
            ),
        ]

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_teacher_materials_for_classroom",
        fake_list_teacher_materials_for_classroom,
    )

    projection = (
        await classroom_course_material_service.read_teacher_course_material_projection(
            CLASSROOM_ID,
            teacher_id=TEACHER_ID,
        )
    )

    assert projection.state == "available"
    assert [item.visibility for item in projection.items] == ["visible", "hidden"]
    assert projection.items[1].material_status == "archived"
    serialized = projection.model_dump_json().lower()
    assert "storage" not in serialized
    assert "provider" not in serialized
    assert "lesson_progression" not in serialized


async def test_teacher_course_material_update_and_hide_append_effective_versions(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    append_calls: list[tuple[str, str, str, int]] = []

    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        return _teacher_access()

    async def fake_get_current_material_for_teacher_update(**kwargs):  # noqa: ANN003
        assert kwargs["classroom_id"] == CLASSROOM_ID
        assert kwargs["material_id"] == MATERIAL_ID
        return _teacher_material_row()

    async def fake_append_material_version(**kwargs):  # noqa: ANN003
        append_calls.append(
            (
                kwargs["title"],
                kwargs["visibility"],
                kwargs["media_asset_id"],
                kwargs["display_order"],
            )
        )
        return {
            "material_id": MATERIAL_ID,
            "version_id": VERSION_ID,
            "media_asset_id": kwargs["media_asset_id"],
        }

    async def fake_list_teacher_materials_for_classroom(**kwargs):  # noqa: ANN003
        return [_teacher_material_row(title="Updated handout", material_version=2)]

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "get_current_material_for_teacher_update",
        fake_get_current_material_for_teacher_update,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "append_material_version",
        fake_append_material_version,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_teacher_materials_for_classroom",
        fake_list_teacher_materials_for_classroom,
    )
    monkeypatch.setattr(classroom_course_material_service, "pool", _FakePool(conn))

    await classroom_course_material_service.update_course_material(
        CLASSROOM_ID,
        MATERIAL_ID,
        schemas.StudioCourseMaterialUpdateRequest(
            title="Updated handout",
            description="New description",
            group_label="Week 2",
            display_order=4,
        ),
        teacher_id=TEACHER_ID,
    )
    await classroom_course_material_service.hide_course_material(
        CLASSROOM_ID,
        MATERIAL_ID,
        teacher_id=TEACHER_ID,
    )

    assert append_calls == [
        ("Updated handout", "visible", MEDIA_ASSET_ID, 4),
        ("Current handout", "hidden", MEDIA_ASSET_ID, 1),
    ]
    assert conn.commits == 2
    assert conn.rollbacks == 0


async def test_teacher_course_material_archive_uses_material_lifecycle(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    archive_calls: list[tuple[str, str]] = []

    async def fake_read_classroom_access(*args, **kwargs):  # noqa: ANN002, ANN003
        return _teacher_access()

    async def fake_archive_material(**kwargs):  # noqa: ANN003
        archive_calls.append((kwargs["classroom_id"], kwargs["material_id"]))
        return {
            "material_id": kwargs["material_id"],
            "classroom_id": kwargs["classroom_id"],
            "material_status": "archived",
        }

    async def fake_list_teacher_materials_for_classroom(**kwargs):  # noqa: ANN003
        return [_teacher_material_row(material_status="archived")]

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "archive_material",
        fake_archive_material,
    )
    monkeypatch.setattr(
        classroom_course_material_service.course_material_repo,
        "list_teacher_materials_for_classroom",
        fake_list_teacher_materials_for_classroom,
    )
    monkeypatch.setattr(classroom_course_material_service, "pool", _FakePool(conn))

    response = await classroom_course_material_service.archive_course_material(
        CLASSROOM_ID,
        MATERIAL_ID,
        teacher_id=TEACHER_ID,
    )

    assert archive_calls == [(CLASSROOM_ID, MATERIAL_ID)]
    assert response.course_material.items[0].material_status == "archived"
    assert conn.commits == 1
    assert conn.rollbacks == 0
