import inspect
import uuid
from datetime import timedelta

import pytest
from psycopg.rows import dict_row

from app import db, repositories
from app.repositories import courses as courses_repo

pytestmark = pytest.mark.anyio("asyncio")


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def lesson_document(text: str) -> dict:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "paragraph",
                "children": [{"text": text}],
            }
        ],
    }


def studio_course_payload(title: str, slug: str) -> dict[str, object]:
    return {
        "title": title,
        "slug": slug,
        "course_group_id": str(uuid.uuid4()),
        "price_amount_cents": None,
        "drip_enabled": False,
        "drip_interval_days": None,
    }


async def register_user(
    client, email: str, password: str, display_name: str
) -> tuple[str, str]:
    register_resp = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
        },
    )
    assert register_resp.status_code == 201, register_resp.text
    tokens = register_resp.json()
    token = tokens["access_token"]

    me_resp = await client.get("/profiles/me", headers=auth_header(token))
    assert me_resp.status_code == 200, me_resp.text
    user_id = me_resp.json()["user_id"]
    create_profile = await client.post(
        "/auth/onboarding/create-profile",
        headers=auth_header(token),
        json={"display_name": display_name, "bio": None},
    )
    assert create_profile.status_code == 200, create_profile.text
    complete = await client.post(
        "/auth/onboarding/complete",
        headers=auth_header(token),
    )
    assert complete.status_code == 200, complete.text
    await repositories.upsert_membership_record(
        user_id,
        status="active",
        source="coupon",
    )
    return token, user_id


async def promote_to_teacher(user_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.auth_subjects
                   SET role = 'teacher'
                 WHERE user_id = %s
                """,
                (user_id,),
            )
            await conn.commit()


async def create_teacher_course_with_lessons(
    async_client,
    *,
    email_prefix: str,
    lesson_specs: list[tuple[str, int]],
) -> tuple[str, str, list[str]]:
    password = "Passw0rd!"
    teacher_token, teacher_id = await register_user(
        async_client,
        f"{email_prefix}_{uuid.uuid4().hex[:6]}@example.org",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    slug = f"{email_prefix}-{uuid.uuid4().hex[:8]}"
    create_course = await async_client.post(
        "/studio/courses",
        headers=auth_header(teacher_token),
        json=studio_course_payload(f"Course {slug}", slug),
    )
    assert create_course.status_code == 200, create_course.text
    course_id = create_course.json()["id"]

    lesson_ids: list[str] = []
    for title, position in lesson_specs:
        create_lesson = await async_client.post(
            f"/studio/courses/{course_id}/lessons",
            headers=auth_header(teacher_token),
            json={
                "lesson_title": title,
                "position": position,
            },
        )
        assert create_lesson.status_code == 200, create_lesson.text
        lesson_ids.append(create_lesson.json()["id"])

    return teacher_token, course_id, lesson_ids


async def read_studio_lesson_items(
    async_client,
    *,
    token: str,
    course_id: str,
) -> list[dict]:
    response = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    return response.json().get("items") or []


async def seed_intro_enrollment(course_id: str, user_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.courses
                   set required_enrollment_source = 'intro'::app.course_enrollment_source
                 where id = %s::uuid
                """,
                (course_id,),
            )
            await conn.commit()
    await courses_repo.create_course_enrollment(
        user_id=user_id,
        course_id=course_id,
        source="intro",
        enrollment_origin="explicit",
    )


async def seed_lesson_completion(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.lesson_completions (
                    user_id,
                    course_id,
                    lesson_id,
                    completion_source
                )
                values (%s::uuid, %s::uuid, %s::uuid, 'manual')
                """,
                (user_id, course_id, lesson_id),
            )
            await conn.commit()


async def seed_custom_drip_schedule(
    *,
    course_id: str,
    lesson_ids: list[str],
    offsets: list[int],
) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "insert into app.course_custom_drip_configs (course_id) values (%s::uuid)",
                (course_id,),
            )
            for lesson_id, offset in zip(lesson_ids, offsets, strict=True):
                await cur.execute(
                    """
                    insert into app.course_custom_drip_lesson_offsets (
                        course_id,
                        lesson_id,
                        unlock_offset_days
                    )
                    values (%s::uuid, %s::uuid, %s)
                    """,
                    (course_id, lesson_id, offset),
                )
            await conn.commit()


async def publish_course_for_learner_surfaces(course_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.courses
                   set visibility = 'public'::app.course_visibility,
                       content_ready = true,
                       sellable = false,
                       price_amount_cents = null
                 where id = %s::uuid
                """,
                (course_id,),
            )
            await conn.commit()


async def seed_continue_learning_state(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.learner_continue_learning_state (
                    user_id,
                    course_id,
                    lesson_id,
                    update_source
                )
                values (%s::uuid, %s::uuid, %s::uuid, 'lesson_view_open')
                on conflict (user_id) do update
                  set course_id = excluded.course_id,
                      lesson_id = excluded.lesson_id,
                      update_source = excluded.update_source
                """,
                (user_id, course_id, lesson_id),
            )
            await conn.commit()


async def learner_state_snapshot(
    *,
    user_id: str,
    course_id: str,
) -> dict[str, list[dict]]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                    lesson_id::text as lesson_id,
                    grant_source,
                    granted_at
                from app.enrollment_lesson_access
                where user_id = %s::uuid
                  and course_id = %s::uuid
                order by lesson_id asc
                """,
                (user_id, course_id),
            )
            access_rows = [dict(row) for row in await cur.fetchall()]
            await cur.execute(
                """
                select
                    lesson_id::text as lesson_id,
                    completion_source,
                    completed_at
                from app.lesson_completions
                where user_id = %s::uuid
                  and course_id = %s::uuid
                order by lesson_id asc
                """,
                (user_id, course_id),
            )
            completion_rows = [dict(row) for row in await cur.fetchall()]
            await cur.execute(
                """
                select
                    course_id::text as course_id,
                    lesson_id::text as lesson_id,
                    update_source
                from app.learner_continue_learning_state
                where user_id = %s::uuid
                """,
                (user_id,),
            )
            continue_rows = [dict(row) for row in await cur.fetchall()]
    return {
        "access": access_rows,
        "completions": completion_rows,
        "continue_learning": continue_rows,
    }


async def read_custom_drip_offsets(course_id: str) -> list[dict]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                    lesson_id::text as lesson_id,
                    unlock_offset_days
                from app.course_custom_drip_lesson_offsets
                where course_id = %s::uuid
                order by lesson_id asc
                """,
                (course_id,),
            )
            return [dict(row) for row in await cur.fetchall()]


async def row_exists(query: str, *params: object) -> bool:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    return bool(row and row[0])


async def lesson_count(course_id: str) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select count(*) from app.lessons where course_id = %s::uuid",
                (course_id,),
            )
            row = await cur.fetchone()
    return int(row[0]) if row else 0


def assert_studio_schedule_locked(response, *, course_id: str) -> None:
    assert response.status_code == 409, response.text
    assert response.json() == {
        "code": "studio_course_schedule_locked",
        "detail": "Schedule-affecting edits are locked after first enrollment.",
        "course_id": course_id,
        "schedule_locked": True,
    }


def assert_destructive_delete_blocked(
    response,
    *,
    target: str,
    target_id: str,
    course_id: str,
    reason_code: str,
) -> None:
    assert response.status_code == 409, response.text
    assert response.json() == {
        "code": "studio_destructive_delete_blocked",
        "detail": "studio_destructive_delete_blocked",
        "target": target,
        "target_id": target_id,
        "course_id": course_id,
        "blocked": True,
        "reason_code": reason_code,
    }


async def read_lesson_content_etag(
    async_client,
    *,
    lesson_id: str,
    token: str,
) -> str:
    response = await async_client.get(
        f"/studio/lessons/{lesson_id}/content",
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"lesson_id", "content_document", "media"}
    etag = response.headers.get("etag")
    assert etag
    return etag


async def test_studio_lessons_belong_directly_to_course(async_client):
    password = "Passw0rd!"
    teacher_token, teacher_id = await register_user(
        async_client,
        f"studio_lessons_teacher_{uuid.uuid4().hex[:6]}@example.org",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    slug = f"studio-course-{uuid.uuid4().hex[:8]}"
    create_course = await async_client.post(
        "/studio/courses",
        headers=auth_header(teacher_token),
        json=studio_course_payload(f"Course {slug}", slug),
    )
    assert create_course.status_code == 200, create_course.text
    course_id = create_course.json()["id"]

    resp_empty = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
    )
    assert resp_empty.status_code == 200, resp_empty.text
    assert resp_empty.json().get("items") == []

    create_lesson = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
        json={
            "lesson_title": "Lesson 1",
            "position": 1,
        },
    )
    assert create_lesson.status_code == 200, create_lesson.text
    lesson = create_lesson.json()
    lesson_id = lesson["id"]
    assert lesson["course_id"] == course_id
    assert "content_markdown" not in lesson

    content = await async_client.patch(
        f"/studio/lessons/{lesson_id}/content",
        headers={
            **auth_header(teacher_token),
            "If-Match": await read_lesson_content_etag(
                async_client,
                lesson_id=lesson_id,
                token=teacher_token,
            ),
        },
        json={"content_document": lesson_document("Hello")},
    )
    assert content.status_code == 200, content.text
    assert content.json()["content_document"] == lesson_document("Hello")

    resp = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
    )
    assert resp.status_code == 200, resp.text
    items = resp.json().get("items") or []
    assert [it.get("id") for it in items] == [lesson_id]
    assert "content_markdown" not in items[0]

    patch = await async_client.patch(
        f"/studio/lessons/{lesson_id}/structure",
        headers=auth_header(teacher_token),
        json={"lesson_title": "Lesson 1 updated"},
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["lesson_title"] == "Lesson 1 updated"
    assert "content_markdown" not in patch.json()


async def test_studio_lesson_structure_title_update_allowed_when_schedule_locked(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-structure-title-locked",
        lesson_specs=[("Lesson 1", 1)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_structure_title_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    response = await async_client.patch(
        f"/studio/lessons/{lesson_ids[0]}/structure",
        headers=auth_header(teacher_token),
        json={"lesson_title": "Lesson 1 renamed", "position": 1},
    )

    assert response.status_code == 200, response.text
    assert response.json()["lesson_title"] == "Lesson 1 renamed"
    assert response.json()["position"] == 1


async def test_studio_lesson_structure_position_update_blocked_when_schedule_locked(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-structure-position-locked",
        lesson_specs=[("Lesson 1", 1)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_structure_position_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    response = await async_client.patch(
        f"/studio/lessons/{lesson_ids[0]}/structure",
        headers=auth_header(teacher_token),
        json={"position": 2},
    )

    assert_studio_schedule_locked(response, course_id=course_id)
    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert items[0]["position"] == 1


async def test_studio_lesson_structure_position_update_allowed_before_attachment(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-structure-position-pre-attach",
        lesson_specs=[("Lesson 1", 1)],
    )

    response = await async_client.patch(
        f"/studio/lessons/{lesson_ids[0]}/structure",
        headers=auth_header(teacher_token),
        json={"position": 2},
    )

    assert response.status_code == 200, response.text
    assert response.json()["position"] == 2
    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert items[0]["position"] == 2


async def test_studio_active_non_custom_course_allows_tail_lesson_append(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-active-tail",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_active_tail_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    response = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
        json={
            "lesson_title": "Optional Enrichment",
            "position": 3,
        },
    )

    assert response.status_code == 200, response.text
    appended_id = response.json()["id"]
    assert appended_id not in lesson_ids
    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item["id"] for item in items] == [*lesson_ids, appended_id]
    assert [item["position"] for item in items] == [1, 2, 3]


async def test_studio_active_non_custom_course_blocks_lesson_insertion(
    async_client,
):
    teacher_token, course_id, _ = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-active-insert",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_active_insert_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    response = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
        json={
            "lesson_title": "Inserted Lesson",
            "position": 2,
        },
    )

    assert_studio_schedule_locked(response, course_id=course_id)
    assert await lesson_count(course_id) == 2


async def test_studio_active_custom_drip_tail_append_preserves_dates_and_waits_until_due(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-active-custom",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    await seed_custom_drip_schedule(
        course_id=course_id,
        lesson_ids=lesson_ids,
        offsets=[0, 7],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_active_custom_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)
    await seed_lesson_completion(
        user_id=student_id, course_id=course_id, lesson_id=lesson_ids[0],
    )
    await seed_continue_learning_state(
        user_id=student_id, course_id=course_id, lesson_id=lesson_ids[0],
    )
    historical_state = await learner_state_snapshot(user_id=student_id, course_id=course_id)
    assert [row["lesson_id"] for row in historical_state["access"]] == [lesson_ids[0]]
    assert historical_state["completions"] and historical_state["continue_learning"]
    old_offsets = await read_custom_drip_offsets(course_id)
    async with db.pool.connection() as conn:
        enrollment_id = (await (await conn.execute(
            "select id from app.course_enrollments where user_id=%s and course_id=%s",
            (student_id, course_id),
        )).fetchone())[0]
        due_before = dict(await (await conn.execute(
            "select id::text,app.enrollment_lesson_due_at(%s,id) from app.lessons where course_id=%s",
            (enrollment_id, course_id),
        )).fetchall())
        now = (await (await conn.execute("select clock_timestamp()")).fetchone())[0]
    assert due_before[lesson_ids[0]] <= now < due_before[lesson_ids[1]]

    response = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
        json={
            "lesson_title": "Custom Drip Tail",
            "position": 3,
        },
    )

    assert response.status_code == 200, response.text
    appended_id = response.json()["id"]
    assert appended_id not in lesson_ids
    assert response.json()["position"] == 3
    assert await lesson_count(course_id) == 3
    offsets_after = await read_custom_drip_offsets(course_id)
    assert [row for row in offsets_after if row["lesson_id"] != appended_id] == old_offsets
    assert next(row["unlock_offset_days"] for row in offsets_after if row["lesson_id"] == appended_id) == 7
    assert await learner_state_snapshot(user_id=student_id, course_id=course_id) == historical_state

    async with db.pool.connection() as conn:
        due_after = dict(await (await conn.execute(
            "select id::text,app.enrollment_lesson_due_at(%s,id) from app.lessons where course_id=%s",
            (enrollment_id, course_id),
        )).fetchall())
        assert {lesson: due_after[lesson] for lesson in lesson_ids} == due_before
        assert due_after[appended_id] == due_before[lesson_ids[1]]
        early = await (await conn.execute(
            "select lesson_id::text from app.canonical_worker_grant_due_enrollment_lesson_access(%s,%s)",
            (enrollment_id, due_after[appended_id] - timedelta(microseconds=1)),
        )).fetchall()
        assert early == []
        await conn.commit()
    assert await learner_state_snapshot(user_id=student_id, course_id=course_id) == historical_state

    async with db.pool.connection() as conn:
        granted = await (await conn.execute(
            "select lesson_id::text from app.canonical_worker_grant_due_enrollment_lesson_access(%s,%s)",
            (enrollment_id, due_after[appended_id]),
        )).fetchall()
        assert {row[0] for row in granted} == {lesson_ids[1], appended_id}
        await conn.commit()
    after_due = await learner_state_snapshot(user_id=student_id, course_id=course_id)
    assert all(row in after_due["access"] for row in historical_state["access"])
    assert {row["lesson_id"] for row in after_due["access"]} == {*lesson_ids, appended_id}
    assert after_due["completions"] == historical_state["completions"]
    assert after_due["continue_learning"] == historical_state["continue_learning"]


async def test_studio_reorder_lessons_updates_positions(async_client):
    password = "Passw0rd!"
    teacher_token, teacher_id = await register_user(
        async_client,
        f"studio_reorder_teacher_{uuid.uuid4().hex[:6]}@example.org",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    slug = f"studio-reorder-{uuid.uuid4().hex[:8]}"
    create_course = await async_client.post(
        "/studio/courses",
        headers=auth_header(teacher_token),
        json=studio_course_payload(f"Course {slug}", slug),
    )
    assert create_course.status_code == 200, create_course.text
    course_id = create_course.json()["id"]

    lesson_ids: list[str] = []
    for index, title in enumerate(("Lesson A", "Lesson B", "Lesson C"), start=1):
        create_lesson = await async_client.post(
            f"/studio/courses/{course_id}/lessons",
            headers=auth_header(teacher_token),
            json={
                "lesson_title": title,
                "position": index * 10,
            },
        )
        assert create_lesson.status_code == 200, create_lesson.text
        lesson_ids.append(create_lesson.json()["id"])

    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_ids[0], "position": 2},
                {"id": lesson_ids[1], "position": 3},
                {"id": lesson_ids[2], "position": 1},
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert reorder.json() == {"ok": True}

    ordered = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(teacher_token),
    )
    assert ordered.status_code == 200, ordered.text
    items = ordered.json().get("items") or []
    assert [item.get("id") for item in items] == [
        lesson_ids[2],
        lesson_ids[0],
        lesson_ids[1],
    ]
    assert [item.get("position") for item in items] == [1, 2, 3]


async def test_studio_reorder_lessons_swaps_adjacent_positions(async_client):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-swap",
        lesson_specs=[("Lesson A", 1), ("Lesson B", 2)],
    )

    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_ids[0], "position": 2},
                {"id": lesson_ids[1], "position": 1},
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert reorder.json() == {"ok": True}

    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == [lesson_ids[1], lesson_ids[0]]
    assert [item.get("position") for item in items] == [1, 2]


async def test_studio_reorder_lessons_moves_last_to_first(async_client):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-last-first",
        lesson_specs=[("Lesson A", 1), ("Lesson B", 2), ("Lesson C", 3)],
    )

    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_ids[2], "position": 1},
                {"id": lesson_ids[0], "position": 2},
                {"id": lesson_ids[1], "position": 3},
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert reorder.json() == {"ok": True}

    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == [
        lesson_ids[2],
        lesson_ids[0],
        lesson_ids[1],
    ]
    assert [item.get("position") for item in items] == [1, 2, 3]


async def test_studio_reorder_lessons_contiguous_positions_avoid_unique_violation(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-unique",
        lesson_specs=[
            ("Lesson A", 1),
            ("Lesson B", 2),
            ("Lesson C", 3),
            ("Lesson D", 4),
        ],
    )

    expected_order = [lesson_ids[3], lesson_ids[2], lesson_ids[1], lesson_ids[0]]
    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_id, "position": position}
                for position, lesson_id in enumerate(expected_order, start=1)
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert reorder.json() == {"ok": True}

    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == expected_order
    assert [item.get("position") for item in items] == [1, 2, 3, 4]


async def test_studio_reorder_lessons_allowed_when_enrolled_preserves_learner_state(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-locked",
        lesson_specs=[("Lesson A", 1), ("Lesson B", 2), ("Lesson C", 3)],
    )
    lesson_c_etag = await read_lesson_content_etag(
        async_client,
        lesson_id=lesson_ids[2],
        token=teacher_token,
    )
    content_response = await async_client.patch(
        f"/studio/lessons/{lesson_ids[2]}/content",
        headers={**auth_header(teacher_token), "If-Match": lesson_c_etag},
        json={"content_document": lesson_document("Lesson C protected content")},
    )
    assert content_response.status_code == 200, content_response.text
    student_token, student_id = await register_user(
        async_client,
        f"studio_reorder_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)
    await seed_lesson_completion(
        user_id=student_id,
        course_id=course_id,
        lesson_id=lesson_ids[0],
    )
    await seed_continue_learning_state(
        user_id=student_id,
        course_id=course_id,
        lesson_id=lesson_ids[1],
    )
    await publish_course_for_learner_surfaces(course_id)
    state_before = await learner_state_snapshot(
        user_id=student_id,
        course_id=course_id,
    )
    expected_order = [lesson_ids[2], lesson_ids[0], lesson_ids[1]]

    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_id, "position": position}
                for position, lesson_id in enumerate(expected_order, start=1)
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert reorder.json() == {"ok": True}

    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == expected_order
    assert [item.get("position") for item in items] == [1, 2, 3]

    state_after = await learner_state_snapshot(
        user_id=student_id,
        course_id=course_id,
    )
    assert state_after == state_before

    lesson_view = await async_client.get(
        f"/courses/lessons/{lesson_ids[2]}",
        headers=auth_header(student_token),
    )
    assert lesson_view.status_code == 200, lesson_view.text
    assert lesson_view.json()["lesson"]["id"] == lesson_ids[2]

    course_entry = await async_client.get(
        f"/courses/{course_id}/entry-view",
        headers=auth_header(student_token),
    )
    assert course_entry.status_code == 200, course_entry.text
    course_entry_payload = course_entry.json()
    assert [lesson["id"] for lesson in course_entry_payload["lessons"]] == expected_order
    assert course_entry_payload["cta"]["action"] == {
        "type": "lesson",
        "lesson_id": lesson_ids[2],
    }

    home_entry = await async_client.get(
        "/home/entry-view",
        headers=auth_header(student_token),
    )
    assert home_entry.status_code == 200, home_entry.text
    ongoing = [
        item
        for item in home_entry.json()["ongoing_courses"]
        if item["course_id"] == course_id
    ]
    assert len(ongoing) == 1
    assert ongoing[0]["progress"]["available_lesson_count"] == 3
    assert ongoing[0]["next_lesson"]["id"] == lesson_ids[2]
    assert ongoing[0]["next_lesson"]["position"] == 1
    assert ongoing[0]["cta"]["action"] == {
        "type": "lesson",
        "lesson_id": lesson_ids[2],
    }


async def test_studio_reorder_lessons_requires_every_existing_lesson_once_when_enrolled(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-active-invalid",
        lesson_specs=[("Lesson A", 1), ("Lesson B", 2), ("Lesson C", 3)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_reorder_invalid_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_ids[2], "position": 1},
                {"id": lesson_ids[0], "position": 2},
            ]
        },
    )

    assert reorder.status_code == 422, reorder.text
    assert reorder.json()["detail"] == (
        "Reorder payload must include every lesson in the course exactly once"
    )
    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == lesson_ids
    assert [item.get("position") for item in items] == [1, 2, 3]


async def test_studio_reorder_lessons_active_custom_drip_preserves_lesson_offsets(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-active-custom-drip",
        lesson_specs=[("Lesson A", 1), ("Lesson B", 2), ("Lesson C", 3)],
    )
    await seed_custom_drip_schedule(
        course_id=course_id,
        lesson_ids=lesson_ids,
        offsets=[0, 7, 7],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_reorder_custom_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)
    access_before = await learner_state_snapshot(
        user_id=student_id,
        course_id=course_id,
    )
    offsets_before = await read_custom_drip_offsets(course_id)
    expected_order = [lesson_ids[0], lesson_ids[2], lesson_ids[1]]

    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_id, "position": position}
                for position, lesson_id in enumerate(expected_order, start=1)
            ]
        },
    )

    assert reorder.status_code == 200, reorder.text
    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == expected_order
    assert [item.get("position") for item in items] == [1, 2, 3]
    assert await read_custom_drip_offsets(course_id) == offsets_before
    assert await learner_state_snapshot(
        user_id=student_id,
        course_id=course_id,
    ) == access_before


async def test_studio_reorder_lessons_active_custom_drip_nonmonotonic_refused(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-reorder-active-custom-drip-nonmono",
        lesson_specs=[("Lesson A", 1), ("Lesson B", 2), ("Lesson C", 3)],
    )
    await seed_custom_drip_schedule(
        course_id=course_id,
        lesson_ids=lesson_ids,
        offsets=[0, 7, 14],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_reorder_nonmono_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)
    access_before = await learner_state_snapshot(
        user_id=student_id,
        course_id=course_id,
    )
    offsets_before = await read_custom_drip_offsets(course_id)

    # The first lesson keeps offset 0, but the by-position schedule would
    # become [0, 14, 7]: the last-positioned lesson would no longer unlock
    # last, so the reorder must be refused and leave the course untouched.
    reorder = await async_client.patch(
        f"/studio/courses/{course_id}/lessons/reorder",
        headers=auth_header(teacher_token),
        json={
            "lessons": [
                {"id": lesson_ids[0], "position": 1},
                {"id": lesson_ids[2], "position": 2},
                {"id": lesson_ids[1], "position": 3},
            ]
        },
    )

    assert reorder.status_code == 422, reorder.text
    assert reorder.json()["detail"] == (
        "Custom drip schedule reorder must keep unlock offsets "
        "nondecreasing by lesson order"
    )
    items = await read_studio_lesson_items(
        async_client,
        token=teacher_token,
        course_id=course_id,
    )
    assert [item.get("id") for item in items] == lesson_ids
    assert [item.get("position") for item in items] == [1, 2, 3]
    assert await read_custom_drip_offsets(course_id) == offsets_before
    assert await learner_state_snapshot(
        user_id=student_id,
        course_id=course_id,
    ) == access_before


def test_repository_reorder_does_not_remap_custom_drip_offsets() -> None:
    source = inspect.getsource(courses_repo.reorder_lessons)

    assert "jsonb_to_recordset" not in source
    assert "Custom drip offset remap failed" not in source
    assert "post-remap" not in source
    assert "nondecreasing by lesson order" not in source


async def test_studio_lesson_delete_allows_pre_attachment_delete(async_client):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-lesson-delete-pre-attach",
        lesson_specs=[("Lesson", 1)],
    )

    deleted = await async_client.delete(
        f"/studio/lessons/{lesson_ids[0]}",
        headers=auth_header(teacher_token),
    )

    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True}
    assert not await row_exists(
        "select exists(select 1 from app.lessons where id = %s::uuid)",
        lesson_ids[0],
    )
    assert (
        await read_studio_lesson_items(
            async_client,
            token=teacher_token,
            course_id=course_id,
        )
        == []
    )


async def test_studio_lesson_delete_blocked_when_course_has_enrollment(
    async_client,
):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-lesson-delete-enrolled",
        lesson_specs=[("Lesson", 1)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_delete_enrolled_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    deleted = await async_client.delete(
        f"/studio/lessons/{lesson_ids[0]}",
        headers=auth_header(teacher_token),
    )

    assert_destructive_delete_blocked(
        deleted,
        target="lesson",
        target_id=lesson_ids[0],
        course_id=course_id,
        reason_code="course_enrollment_exists",
    )
    assert await row_exists(
        "select exists(select 1 from app.lessons where id = %s::uuid)",
        lesson_ids[0],
    )


async def test_studio_lesson_delete_blocked_when_completion_exists(async_client):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-lesson-delete-completed",
        lesson_specs=[("Lesson", 1)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_delete_completed_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_lesson_completion(
        user_id=student_id,
        course_id=course_id,
        lesson_id=lesson_ids[0],
    )

    deleted = await async_client.delete(
        f"/studio/lessons/{lesson_ids[0]}",
        headers=auth_header(teacher_token),
    )

    assert_destructive_delete_blocked(
        deleted,
        target="lesson",
        target_id=lesson_ids[0],
        course_id=course_id,
        reason_code="lesson_completion_exists",
    )
    assert await row_exists(
        "select exists(select 1 from app.lesson_completions where lesson_id = %s::uuid)",
        lesson_ids[0],
    )


async def test_studio_course_delete_allows_pre_attachment_delete(async_client):
    teacher_token, course_id, _ = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-course-delete-pre-attach",
        lesson_specs=[("Lesson", 1)],
    )

    deleted = await async_client.delete(
        f"/studio/courses/{course_id}",
        headers=auth_header(teacher_token),
    )

    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True}
    assert not await row_exists(
        "select exists(select 1 from app.courses where id = %s::uuid)",
        course_id,
    )


async def test_studio_course_delete_blocked_when_course_has_enrollment(
    async_client,
):
    teacher_token, course_id, _ = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-course-delete-enrolled",
        lesson_specs=[("Lesson", 1)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_course_delete_enrolled_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_intro_enrollment(course_id, student_id)

    deleted = await async_client.delete(
        f"/studio/courses/{course_id}",
        headers=auth_header(teacher_token),
    )

    assert_destructive_delete_blocked(
        deleted,
        target="course",
        target_id=course_id,
        course_id=course_id,
        reason_code="course_enrollment_exists",
    )
    assert await row_exists(
        "select exists(select 1 from app.courses where id = %s::uuid)",
        course_id,
    )


async def test_studio_course_delete_blocked_when_completion_exists(async_client):
    teacher_token, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="studio-course-delete-completed",
        lesson_specs=[("Lesson", 1)],
    )
    _, student_id = await register_user(
        async_client,
        f"studio_course_delete_completed_student_{uuid.uuid4().hex[:6]}@example.org",
        "Passw0rd!",
        "Student",
    )
    await seed_lesson_completion(
        user_id=student_id,
        course_id=course_id,
        lesson_id=lesson_ids[0],
    )

    deleted = await async_client.delete(
        f"/studio/courses/{course_id}",
        headers=auth_header(teacher_token),
    )

    assert_destructive_delete_blocked(
        deleted,
        target="course",
        target_id=course_id,
        course_id=course_id,
        reason_code="lesson_completion_exists",
    )
    assert await row_exists(
        "select exists(select 1 from app.lesson_completions where course_id = %s::uuid)",
        course_id,
    )
