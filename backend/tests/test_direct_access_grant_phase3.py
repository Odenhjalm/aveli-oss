from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from app import db, permissions, schemas
from app.capability_route_registry import lookup_capability_route_classification
from app.main import app
from app.routes import studio as studio_routes
from app.services.direct_access_grant_service import (
    DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT,
    DIRECT_ACCESS_EMPTY_GRANT,
    DIRECT_ACCESS_INVALID_TARGET_SELECTOR,
    DIRECT_ACCESS_UNKNOWN_USER,
    DirectAccessGrantService,
    DirectAccessGrantServiceError,
)


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
TEACHER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class _FakeDirectAccessGrantRepository:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def create_direct_access_grant_atomic(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "status": "succeeded",
            "request_id": kwargs["request_id"],
            "audit_event_id": str(uuid4()),
            "target_user_id": kwargs.get("user_id") or str(uuid4()),
            "target_email": kwargs.get("email"),
            "membership_result": {
                "status": "not_requested",
                "membership_id": None,
                "source": None,
                "expires_at": None,
            },
            "requested_courses": kwargs["course_ids"],
            "requested_families": kwargs["course_family_ids"],
            "expanded_courses": kwargs["course_ids"],
            "created_enrollments": [],
            "existing_enrollments": [],
        }


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_teacher(user_id: str = TEACHER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": "teacher@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


async def _insert_subject(
    conn,
    user_id: str,
    *,
    role: str = "learner",
    email: str | None = None,
    deletion_state: str = "active",
) -> None:
    await conn.execute(
        """
        insert into app.auth_subjects (
          user_id,
          email,
          role,
          onboarding_state,
          deletion_state
        )
        values (
          %s::uuid,
          %s,
          %s::app.auth_subject_role,
          'completed'::app.onboarding_state,
          %s::app.auth_subject_deletion_state
        )
        on conflict (user_id) do update
          set email = excluded.email,
              role = excluded.role,
              onboarding_state = excluded.onboarding_state,
              deletion_state = excluded.deletion_state,
              updated_at = now()
        """,
        (user_id, email, role, deletion_state),
    )


async def _insert_course_family(
    conn,
    *,
    family_id: str,
    teacher_id: str,
    name: str,
) -> None:
    await conn.execute(
        """
        insert into app.course_families (id, name, teacher_id)
        values (%s::uuid, %s, %s::uuid)
        """,
        (family_id, name, teacher_id),
    )


async def _insert_course(
    conn,
    course_id: str,
    *,
    teacher_id: str,
    family_id: str,
    group_position: int,
    required_source: str = "purchase",
) -> None:
    await conn.execute(
        """
        insert into app.courses (
          id,
          teacher_id,
          title,
          slug,
          course_group_id,
          group_position,
          required_enrollment_source
        )
        values (
          %s::uuid,
          %s::uuid,
          %s,
          %s,
          %s::uuid,
          %s,
          %s::app.course_enrollment_source
        )
        """,
        (
            course_id,
            teacher_id,
            f"Direct Grant {course_id}",
            f"direct-grant-{course_id}",
            family_id,
            group_position,
            required_source,
        ),
    )


async def _insert_lesson(
    conn,
    lesson_id: str,
    *,
    course_id: str,
    position: int,
) -> None:
    await conn.execute(
        """
        insert into app.lessons (id, course_id, lesson_title, position)
        values (%s::uuid, %s::uuid, %s, %s)
        """,
        (lesson_id, course_id, f"Lesson {position}", position),
    )


async def _seed_teacher_target_course(
    *,
    target_email: str = "target@example.com",
    required_source: str = "purchase",
    teacher_id: str = TEACHER_ID,
) -> dict[str, str]:
    target_id = str(uuid4())
    family_id = str(uuid4())
    course_id = str(uuid4())
    lesson_ids = [str(uuid4()), str(uuid4())]
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        await _insert_subject(conn, teacher_id, role="teacher", email="teacher@example.com")
        await _insert_subject(conn, target_id, email=target_email)
        await _insert_course_family(
            conn,
            family_id=family_id,
            teacher_id=teacher_id,
            name=f"Family {family_id}",
        )
        await _insert_course(
            conn,
            course_id,
            teacher_id=teacher_id,
            family_id=family_id,
            group_position=0,
            required_source=required_source,
        )
        for position, lesson_id in enumerate(lesson_ids, start=1):
            await _insert_lesson(conn, lesson_id, course_id=course_id, position=position)
        await conn.commit()
    return {
        "target_id": target_id,
        "target_email": target_email,
        "family_id": family_id,
        "course_id": course_id,
        "lesson_ids": ",".join(lesson_ids),
    }


async def test_service_normalizes_request_and_rejects_invalid_selectors() -> None:
    repository = _FakeDirectAccessGrantRepository()
    service = DirectAccessGrantService(repository=repository)  # type: ignore[arg-type]
    course_id = uuid4()

    payload = schemas.DirectAccessGrantRequest(
        client_request_id=uuid4(),
        email=" Target@Example.COM ",
        course_ids=[course_id, course_id],
        reason="  Teacher   support  ",
        note="   ",
    )
    await service.create_direct_access_grant(teacher_id=TEACHER_ID, payload=payload)

    assert repository.calls[0]["email"] == "target@example.com"
    assert repository.calls[0]["course_ids"] == [str(course_id)]
    assert repository.calls[0]["reason"] == "Teacher support"
    assert repository.calls[0]["note"] is None

    invalid_payload = schemas.DirectAccessGrantRequest(
        client_request_id=uuid4(),
        email="target@example.com",
        user_id=uuid4(),
        course_ids=[uuid4()],
        reason="reason",
    )
    with pytest.raises(DirectAccessGrantServiceError) as exc_info:
        await service.create_direct_access_grant(
            teacher_id=TEACHER_ID,
            payload=invalid_payload,
        )
    assert exc_info.value.code == DIRECT_ACCESS_INVALID_TARGET_SELECTOR

    empty_payload = schemas.DirectAccessGrantRequest(
        client_request_id=uuid4(),
        user_id=uuid4(),
        reason="reason",
    )
    with pytest.raises(DirectAccessGrantServiceError) as empty_exc:
        await service.create_direct_access_grant(
            teacher_id=TEACHER_ID,
            payload=empty_payload,
        )
    assert empty_exc.value.code == DIRECT_ACCESS_EMPTY_GRANT


async def test_studio_direct_access_grant_route_uses_teacher_entry_and_service(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    request_id = str(uuid4())
    course_id = str(uuid4())

    class FakeService:
        async def create_direct_access_grant(self, *, teacher_id: str, payload):
            assert teacher_id == TEACHER_ID
            assert str(payload.client_request_id) == request_id
            return {
                "status": "succeeded",
                "request_id": request_id,
                "audit_event_id": str(uuid4()),
                "target_user_id": str(uuid4()),
                "target_email": "target@example.com",
                "membership_result": {
                    "status": "not_requested",
                    "membership_id": None,
                    "source": None,
                    "expires_at": None,
                },
                "requested_courses": [course_id],
                "requested_families": [],
                "expanded_courses": [course_id],
                "created_enrollments": [],
                "existing_enrollments": [],
            }

    monkeypatch.setattr(
        studio_routes,
        "direct_access_grant_service",
        FakeService(),
    )

    response = await async_client.post(
        "/studio/direct-access-grants",
        json={
            "client_request_id": request_id,
            "email": "target@example.com",
            "course_ids": [course_id],
            "reason": "manual support",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["request_id"] == request_id
    assert body["expanded_courses"] == [course_id]


async def test_studio_direct_access_grant_route_maps_service_error(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()

    class FakeService:
        async def create_direct_access_grant(self, *, teacher_id: str, payload):
            del teacher_id, payload
            raise DirectAccessGrantServiceError(DIRECT_ACCESS_UNKNOWN_USER)

    monkeypatch.setattr(
        studio_routes,
        "direct_access_grant_service",
        FakeService(),
    )

    response = await async_client.post(
        "/studio/direct-access-grants",
        json={
            "client_request_id": str(uuid4()),
            "email": "missing@example.com",
            "course_ids": [str(uuid4())],
            "reason": "manual support",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == {"code": DIRECT_ACCESS_UNKNOWN_USER}


async def test_studio_direct_access_grant_route_maps_schema_errors_to_invalid_request(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()

    class FakeService:
        async def create_direct_access_grant(self, *, teacher_id: str, payload):
            del teacher_id, payload
            raise AssertionError("invalid request must not reach service")

    monkeypatch.setattr(
        studio_routes,
        "direct_access_grant_service",
        FakeService(),
    )

    missing_request_id = await async_client.post(
        "/studio/direct-access-grants",
        json={
            "email": "target@example.com",
            "course_ids": [str(uuid4())],
            "reason": "manual support",
        },
    )
    extra_field = await async_client.post(
        "/studio/direct-access-grants",
        json={
            "client_request_id": str(uuid4()),
            "email": "target@example.com",
            "course_ids": [str(uuid4())],
            "reason": "manual support",
            "unexpected": True,
        },
    )

    assert missing_request_id.status_code == 422
    assert missing_request_id.json()["detail"] == {"code": "invalid_request"}
    assert extra_field.status_code == 422
    assert extra_field.json()["detail"] == {"code": "invalid_request"}


async def test_direct_access_grant_creates_membership_family_enrollment_audit_and_replays() -> None:
    target_email = f"target-{uuid4().hex}@example.com"
    seeded = await _seed_teacher_target_course(target_email=target_email)
    service = DirectAccessGrantService()
    request_id = uuid4()
    payload = schemas.DirectAccessGrantRequest(
        client_request_id=request_id,
        email=f" {target_email.upper()} ",
        course_family_ids=[seeded["family_id"]],
        membership_duration_days=14,
        reason="manual access",
        note="  ",
    )

    response = await service.create_direct_access_grant(
        teacher_id=TEACHER_ID,
        payload=payload,
    )
    replay = await service.create_direct_access_grant(
        teacher_id=TEACHER_ID,
        payload=payload,
    )

    assert response["status"] == "succeeded"
    assert response["target_user_id"] == seeded["target_id"]
    assert response["target_email"] == target_email
    assert response["membership_result"]["status"] == "created"
    assert response["membership_result"]["source"] == "teacher_manual_grant"
    assert response["requested_families"] == [seeded["family_id"]]
    assert response["expanded_courses"] == [seeded["course_id"]]
    assert response["created_enrollments"][0]["course_id"] == seeded["course_id"]
    assert replay["status"] == "idempotent_replay"
    assert replay["audit_event_id"] == response["audit_event_id"]

    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        audit_cursor = await conn.execute(
            """
            select count(*)
              from app.direct_access_grant_audit_events
             where request_id = %s::uuid
               and outcome = 'succeeded'
            """,
            (str(request_id),),
        )
        lesson_access_cursor = await conn.execute(
            """
            select count(*)
              from app.enrollment_lesson_access
             where user_id = %s::uuid
               and course_id = %s::uuid
               and grant_source = 'teacher_manual_grant_initial_unlock'
            """,
            (seeded["target_id"], seeded["course_id"]),
        )
        enrollment_cursor = await conn.execute(
            """
            select count(*)
              from app.course_enrollments
             where user_id = %s::uuid
               and course_id = %s::uuid
               and source = 'teacher_manual_grant'::app.course_enrollment_source
            """,
            (seeded["target_id"], seeded["course_id"]),
        )
        audit_count = (await audit_cursor.fetchone())[0]
        lesson_access_count = (await lesson_access_cursor.fetchone())[0]
        enrollment_count = (await enrollment_cursor.fetchone())[0]

    assert audit_count == 1
    assert lesson_access_count == 2
    assert enrollment_count == 1


async def test_direct_access_grant_detects_duplicate_request_conflict() -> None:
    target_email = f"conflict-{uuid4().hex}@example.com"
    seeded = await _seed_teacher_target_course(target_email=target_email)
    service = DirectAccessGrantService()
    request_id = uuid4()
    payload = schemas.DirectAccessGrantRequest(
        client_request_id=request_id,
        email=target_email,
        course_ids=[seeded["course_id"]],
        reason="first reason",
    )
    conflict_payload = schemas.DirectAccessGrantRequest(
        client_request_id=request_id,
        email=target_email,
        course_ids=[seeded["course_id"]],
        reason="different reason",
    )
    selector_conflict_payload = schemas.DirectAccessGrantRequest(
        client_request_id=request_id,
        user_id=seeded["target_id"],
        course_ids=[seeded["course_id"]],
        reason="first reason",
    )

    await service.create_direct_access_grant(teacher_id=TEACHER_ID, payload=payload)
    with pytest.raises(DirectAccessGrantServiceError) as exc_info:
        await service.create_direct_access_grant(
            teacher_id=TEACHER_ID,
            payload=conflict_payload,
        )
    with pytest.raises(DirectAccessGrantServiceError) as selector_exc:
        await service.create_direct_access_grant(
            teacher_id=TEACHER_ID,
            payload=selector_conflict_payload,
        )

    assert exc_info.value.code == DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT
    assert selector_exc.value.code == DIRECT_ACCESS_DUPLICATE_REQUEST_CONFLICT


async def test_direct_access_grant_user_id_selector_replays_deterministically() -> None:
    seeded = await _seed_teacher_target_course(
        target_email=f"user-id-selector-{uuid4().hex}@example.com"
    )
    service = DirectAccessGrantService()
    payload = schemas.DirectAccessGrantRequest(
        client_request_id=uuid4(),
        user_id=seeded["target_id"],
        course_ids=[seeded["course_id"]],
        reason="user id grant",
    )

    response = await service.create_direct_access_grant(
        teacher_id=TEACHER_ID,
        payload=payload,
    )
    replay = await service.create_direct_access_grant(
        teacher_id=TEACHER_ID,
        payload=payload,
    )

    assert response["status"] == "succeeded"
    assert replay["status"] == "idempotent_replay"
    assert response["target_user_id"] == seeded["target_id"]
    assert replay["target_user_id"] == seeded["target_id"]
    assert response["target_email"] is None
    assert replay["target_email"] is None


async def test_direct_access_grant_rejects_intro_course_and_rolls_back_membership() -> None:
    target_email = f"intro-target-{uuid4().hex}@example.com"
    seeded = await _seed_teacher_target_course(
        target_email=target_email,
        required_source="intro",
    )
    service = DirectAccessGrantService()
    payload = schemas.DirectAccessGrantRequest(
        client_request_id=uuid4(),
        user_id=seeded["target_id"],
        course_ids=[seeded["course_id"]],
        membership_duration_days=30,
        reason="should rollback",
    )

    with pytest.raises(DirectAccessGrantServiceError) as exc_info:
        await service.create_direct_access_grant(teacher_id=TEACHER_ID, payload=payload)

    assert exc_info.value.code == "course_not_purchase_classified"
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        membership_cursor = await conn.execute(
            "select count(*) from app.memberships where user_id = %s::uuid",
            (seeded["target_id"],),
        )
        audit_cursor = await conn.execute(
            """
            select count(*)
              from app.direct_access_grant_audit_events
             where target_user_id = %s::uuid
            """,
            (seeded["target_id"],),
        )
        membership_count = (await membership_cursor.fetchone())[0]
        audit_count = (await audit_cursor.fetchone())[0]

    assert membership_count == 0
    assert audit_count == 0


def test_direct_access_phase4_keeps_forbidden_lifecycles_out_of_scope() -> None:
    backend_direct_sources = "\n".join(
        path.read_text(encoding="utf-8").lower()
        for path in (
            ROOT / "backend" / "app" / "repositories" / "direct_access_grants.py",
            ROOT / "backend" / "app" / "services" / "direct_access_grant_service.py",
        )
    )
    studio_repository_source = (
        ROOT / "frontend" / "lib" / "features" / "studio" / "data" / "studio_repository.dart"
    ).read_text(encoding="utf-8")
    direct_method_start = studio_repository_source.index(
        "Future<DirectAccessGrantResponse> createDirectAccessGrant"
    )
    direct_method_end = studio_repository_source.index(
        "Future<List<CourseStudio>> myCourses",
        direct_method_start,
    )
    direct_method_source = studio_repository_source[
        direct_method_start:direct_method_end
    ].lower()
    invitation_method_start = studio_repository_source.index(
        "Future<Map<String, Object?>> createInvitation"
    )
    invitation_method_source = studio_repository_source[
        invitation_method_start:direct_method_start
    ].lower()
    mounted_direct_access_routes = sorted(
        {
            (method, route.path)
            for route in app.routes
            for method in getattr(route, "methods", ())
            if "direct-access-grants" in route.path
            or "direct_access_grant" in getattr(route, "name", "")
        }
    )

    assert direct_method_source.count("/studio/direct-access-grants") == 1
    assert "/studio/invitations" not in direct_method_source
    assert "activate" not in direct_method_source
    assert "/studio/direct-access-grants" not in invitation_method_source
    assert mounted_direct_access_routes == [
        ("POST", "/studio/direct-access-grants"),
    ]
    assert "teacher_home_page.dart" not in backend_direct_sources
    assert "app.canonical_create_teacher_grant_membership" in backend_direct_sources
    assert (
        "app.canonical_create_teacher_grant_course_enrollment"
        in backend_direct_sources
    )
    assert "insert into app.direct_access_grant_audit_events" in backend_direct_sources
    for forbidden_write_surface in (
        "app.invitations",
        "app.invitation_course_grants",
        "app.billing_logs",
        "app.orders",
        "app.payments",
        "app.payment_events",
        "app.auth_events",
    ):
        assert forbidden_write_surface not in backend_direct_sources


def test_direct_access_route_has_capability_registry_classification() -> None:
    record = lookup_capability_route_classification(
        "POST",
        "/studio/direct-access-grants",
    )

    assert record is not None
    assert record.auth_boundary == "teacher_entry"
    assert record.route_group == "teacher_direct_access_grant_mutation"
    assert "teacher_direct_access_grant_mutation" in record.capabilities
    assert record.contract_owner.endswith(
        "/direct_access_grant_authority_contract.md"
    )
