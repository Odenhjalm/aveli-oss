from __future__ import annotations

import asyncio
import uuid

import pytest
from psycopg.rows import dict_row

from app import db, repositories
from app.repositories import courses as courses_repo

pytestmark = pytest.mark.anyio("asyncio")


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def studio_course_payload(title: str, slug: str) -> dict[str, object]:
    return {
        "title": title,
        "slug": slug,
        "course_group_id": str(uuid.uuid4()),
        "price_amount_cents": None,
        "drip_enabled": False,
        "drip_interval_days": None,
    }


def paragraph_document(text: str) -> dict[str, object]:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "paragraph",
                "children": [{"text": text}],
            }
        ],
    }


def media_document() -> dict[str, object]:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "media",
                "id": "media-block",
                "media_type": "image",
                "lesson_media_id": str(uuid.uuid4()),
            }
        ],
    }


async def register_user(
    client,
    email: str,
    password: str = "Passw0rd!",
    display_name: str = "Studio User",
) -> tuple[str, str]:
    register_resp = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
        },
    )
    assert register_resp.status_code == 201, register_resp.text
    token = register_resp.json()["access_token"]

    me_resp = await client.get("/profiles/me", headers=auth_header(token))
    assert me_resp.status_code == 200, me_resp.text
    user_id = str(me_resp.json()["user_id"])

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
                update app.auth_subjects
                   set role = 'teacher'
                 where user_id = %s::uuid
                """,
                (user_id,),
            )
            await conn.commit()


async def create_teacher_course_with_lessons(
    async_client,
    *,
    email_prefix: str,
    lesson_specs: list[tuple[str, int]],
) -> tuple[str, str, str, list[str]]:
    teacher_token, teacher_id = await register_user(
        async_client,
        f"{email_prefix}_{uuid.uuid4().hex[:8]}@example.org",
        display_name="Exercise Teacher",
    )
    await promote_to_teacher(teacher_id)

    slug = f"{email_prefix}-{uuid.uuid4().hex[:8]}"
    create_course = await async_client.post(
        "/studio/courses",
        headers=auth_header(teacher_token),
        json=studio_course_payload(f"Course {slug}", slug),
    )
    assert create_course.status_code == 200, create_course.text
    course_id = str(create_course.json()["id"])

    lesson_ids: list[str] = []
    for title, position in lesson_specs:
        create_lesson = await async_client.post(
            f"/studio/courses/{course_id}/lessons",
            headers=auth_header(teacher_token),
            json={"lesson_title": title, "position": position},
        )
        assert create_lesson.status_code == 200, create_lesson.text
        lesson_ids.append(str(create_lesson.json()["id"]))

    return teacher_token, teacher_id, course_id, lesson_ids


async def create_exercise(
    async_client,
    *,
    token: str,
    lesson_id: str,
    title: str,
    position: int,
    unlock_offset_days: int = 0,
) -> dict[str, object]:
    response = await async_client.post(
        f"/studio/lessons/{lesson_id}/exercises",
        headers=auth_header(token),
        json={
            "exercise_title": title,
            "position": position,
            "unlock_offset_days": unlock_offset_days,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def read_exercise_content_etag(
    async_client,
    *,
    token: str,
    exercise_id: str,
) -> str:
    response = await async_client.get(
        f"/studio/exercises/{exercise_id}/content",
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    etag = response.headers.get("etag")
    assert etag
    return etag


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


async def scalar(query: str, params: tuple[object, ...]) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    assert row is not None
    return int(row[0])


async def lesson_positions(course_id: str) -> list[int]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select position
                from app.lessons
                where course_id = %s::uuid
                order by position asc
                """,
                (course_id,),
            )
            rows = await cur.fetchall()
    return [int(row[0]) for row in rows]


async def removal_audit_actions(
    *,
    target_type: str,
    target_id: str,
    actor_user_id: str,
    reason: str,
) -> list[str]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select action
                from app.course_content_removal_audit
                where target_type = %s
                  and target_id = %s::uuid
                  and actor_user_id = %s::uuid
                  and reason = %s
                order by case action
                    when 'retired' then 1
                    when 'hard_deleted' then 2
                    else 3
                  end
                """,
                (target_type, target_id, actor_user_id, reason),
            )
            rows = await cur.fetchall()
    return [str(row[0]) for row in rows]


def assert_schedule_locked(response, course_id: str) -> None:
    assert response.status_code == 409, response.text
    assert response.json() == {
        "code": "studio_course_schedule_locked",
        "detail": "Schedule-affecting edits are locked after first enrollment.",
        "course_id": course_id,
        "schedule_locked": True,
    }


async def exercise_records(lesson_id):
    async with db.pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                select to_jsonb(e) as exercise, to_jsonb(c) as content,
                       to_jsonb(d) as timing, to_jsonb(a) as retirement
                from app.lesson_exercises e
                join app.lesson_exercise_contents c on c.exercise_id = e.id
                join app.lesson_exercise_drip_offsets d on d.exercise_id = e.id
                left join app.course_content_removal_audit a on a.exercise_id = e.id
                where e.lesson_id = %s::uuid
                order by e.position
                """,
                (lesson_id,),
            )
            return await cur.fetchall()


async def save_exercise_document(client, token, exercise_id, document):
    etag = await read_exercise_content_etag(
        client, token=token, exercise_id=exercise_id
    )
    saved = await client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": document},
    )
    assert saved.status_code == 200
    assert saved.json()["content_document"] == document


@pytest.fixture
async def lesson_with_retired_exercises(async_client):
    (
        token,
        teacher_id,
        course_id,
        (lesson_id,),
    ) = await create_teacher_course_with_lessons(
        async_client, email_prefix="exercise_append", lesson_specs=[("Lektion", 1)]
    )
    retired_ids = []
    for position in (1, 2):
        created = await create_exercise(
            async_client,
            token=token,
            lesson_id=lesson_id,
            title=f"Tidigare övning {position}",
            position=position,
        )
        exercise_id = created["id"]
        retired_ids.append(exercise_id)
        await save_exercise_document(
            async_client,
            token,
            exercise_id,
            paragraph_document(f"Äldre innehåll {position}"),
        )
    for exercise_id in reversed(retired_ids):
        retired = await async_client.post(
            f"/studio/exercises/{exercise_id}/retire",
            headers=auth_header(token),
            json={"reason": "Ersatt kursmaterial"},
        )
        assert retired.status_code == 200

    before = await exercise_records(lesson_id)
    assert [row["exercise"]["id"] for row in before] == retired_ids
    for position, row in enumerate(before, start=1):
        exercise = row["exercise"]
        assert exercise["position"] == position
        assert exercise["retired"] is True
        assert exercise["retired_at"] and exercise["retired_by"] == teacher_id
        assert exercise["retirement_reason"] == "Ersatt kursmaterial"
        assert row["retirement"]["action"] == "retired"
        assert row["content"]["content_document"] == paragraph_document(
            f"Äldre innehåll {position}"
        )

    visible = await async_client.get(
        f"/studio/lessons/{lesson_id}/exercises", headers=auth_header(token)
    )
    assert visible.status_code == 200
    assert visible.json()["items"] == []
    return token, course_id, lesson_id, before


@pytest.mark.parametrize(
    ("legacy_position", "locked"), [(None, False), (1, False), (1, True)]
)
async def test_studio_append_after_retirement(
    async_client, lesson_with_retired_exercises, legacy_position, locked
):
    token, course_id, lesson_id, before = lesson_with_retired_exercises
    headers = auth_header(token)
    path = f"/studio/lessons/{lesson_id}/exercises"
    if locked:
        _, learner_id = await register_user(
            async_client, f"append_{uuid.uuid4().hex}@example.org"
        )
        await seed_intro_enrollment(course_id, learner_id)

    payload = {"exercise_title": "Ny övning"}
    if legacy_position is not None:
        payload["position"] = legacy_position
    response = await async_client.post(path, headers=headers, json=payload)
    assert response.status_code == 200
    created = response.json()
    assert created["position"] == 3
    assert created["id"] not in [row["exercise"]["id"] for row in before]
    after = await exercise_records(lesson_id)
    assert after[:-1] == before
    new = after[-1]
    assert new["exercise"]["id"] == created["id"]
    assert new["exercise"]["position"] == 3
    assert new["content"]["content_document"]["blocks"] == []
    assert new["timing"]["unlock_offset_days"] == created["unlock_offset_days"] == 0

    document = paragraph_document("Ett nytt steg i lektionen.")
    await save_exercise_document(async_client, token, created["id"], document)
    reloaded = await async_client.get(path, headers=headers)
    assert reloaded.status_code == 200
    assert reloaded.json()["items"] == [created]
    content = await async_client.get(
        f"/studio/exercises/{created['id']}/content", headers=headers
    )
    assert content.status_code == 200
    assert content.json()["content_document"] == document
    assert (await exercise_records(lesson_id))[:-1] == before


async def test_simultaneous_studio_appends_after_retirement(
    async_client, lesson_with_retired_exercises
):
    token, course_id, lesson_id, before = lesson_with_retired_exercises
    path = f"/studio/lessons/{lesson_id}/exercises"
    async with asyncio.TaskGroup() as group:
        async with db.pool.connection() as holder:
            await courses_repo._acquire_course_transition_lock(
                holder, scope="course", key=course_id
            )
            requests = [
                group.create_task(
                    async_client.post(
                        path, headers=auth_header(token), json={"exercise_title": title}
                    )
                )
                for title in ("Övning A", "Övning B")
            ]
            async with asyncio.timeout(10):
                while True:
                    cursor = await holder.execute("""
                        with recursive waiting(pid) as (
                            select pg_backend_pid()
                            union
                            select l.pid from pg_locks l
                            join waiting w on w.pid = any(pg_blocking_pids(l.pid))
                            where not l.granted
                        )
                        select count(*) - 1 from waiting
                    """)
                    if (await cursor.fetchone())[0] == 2:
                        break
                    await asyncio.sleep(0.01)

    responses = [request.result() for request in requests]
    assert [r.status_code for r in responses] == [200, 200]
    persisted = {r.json()["id"]: r.json()["position"] for r in responses}
    assert set(persisted.values()) == {3, 4}
    after = await exercise_records(lesson_id)
    assert after[:2] == before
    assert {
        row["exercise"]["id"]: row["exercise"]["position"] for row in after[2:]
    } == persisted
    visible = await async_client.get(path, headers=auth_header(token))
    assert visible.status_code == 200
    assert {row["id"]: row["position"] for row in visible.json()["items"]} == persisted


async def test_studio_lesson_exercises_create_list_and_keep_lessons_top_level(
    async_client,
):
    token, _, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_create",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    lesson_one_id = lesson_ids[0]

    empty = await async_client.get(
        f"/studio/lessons/{lesson_one_id}/exercises",
        headers=auth_header(token),
    )
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"items": []}

    exercise_two = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_one_id,
        title="Exercise 2",
        position=2,
        unlock_offset_days=3,
    )
    exercise_one = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_one_id,
        title="Exercise 1",
        position=1,
        unlock_offset_days=0,
    )

    listed = await async_client.get(
        f"/studio/lessons/{lesson_one_id}/exercises",
        headers=auth_header(token),
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [item["id"] for item in items] == [exercise_one["id"], exercise_two["id"]]
    assert [item["position"] for item in items] == [1, 2]
    assert [item["unlock_offset_days"] for item in items] == [0, 3]

    course_lessons = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
    )
    assert course_lessons.status_code == 200, course_lessons.text
    lesson_items = course_lessons.json()["items"]
    assert [item["id"] for item in lesson_items] == lesson_ids
    assert [item["position"] for item in lesson_items] == [1, 2]
    assert all("exercises" not in item for item in lesson_items)

    assert await scalar(
        "select count(*) from app.lessons where course_id = %s::uuid",
        (course_id,),
    ) == 2
    for exercise_id in (exercise_one["id"], exercise_two["id"]):
        assert await scalar(
            "select count(*) from app.lesson_exercise_contents where exercise_id = %s::uuid",
            (exercise_id,),
        ) == 1
        assert await scalar(
            "select count(*) from app.lesson_exercise_drip_offsets where exercise_id = %s::uuid",
            (exercise_id,),
        ) == 1
        assert await scalar(
            "select count(*) from app.lesson_contents where lesson_id = %s::uuid",
            (exercise_id,),
        ) == 0


async def test_studio_lesson_exercise_structure_timing_reorder_and_scope(
    async_client,
):
    token, _, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_reorder",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    lesson_one_id, lesson_two_id = lesson_ids
    first = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_one_id,
        title="First",
        position=1,
    )
    second = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_one_id,
        title="Second",
        position=2,
    )
    other_lesson_exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_two_id,
        title="Other lesson",
        position=1,
    )

    structure = await async_client.patch(
        f"/studio/exercises/{first['id']}/structure",
        headers=auth_header(token),
        json={"exercise_title": "Renamed"},
    )
    assert structure.status_code == 200, structure.text
    assert structure.json()["exercise_title"] == "Renamed"
    assert structure.json()["position"] == 1

    forbidden_structure_field = await async_client.patch(
        f"/studio/exercises/{first['id']}/structure",
        headers=auth_header(token),
        json={"exercise_title": "No move", "position": 2},
    )
    assert forbidden_structure_field.status_code == 422, forbidden_structure_field.text

    timing = await async_client.patch(
        f"/studio/exercises/{first['id']}/timing",
        headers=auth_header(token),
        json={"unlock_offset_days": 5},
    )
    assert timing.status_code == 200, timing.text
    assert timing.json()["unlock_offset_days"] == 5

    reorder = await async_client.patch(
        f"/studio/lessons/{lesson_one_id}/exercises/reorder",
        headers=auth_header(token),
        json={
            "items": [
                {"id": second["id"], "position": 1},
                {"id": first["id"], "position": 2},
            ]
        },
    )
    assert reorder.status_code == 200, reorder.text
    assert [item["id"] for item in reorder.json()["items"]] == [
        second["id"],
        first["id"],
    ]
    assert [item["position"] for item in reorder.json()["items"]] == [1, 2]
    assert await lesson_positions(course_id) == [1, 2]

    cross_lesson = await async_client.patch(
        f"/studio/lessons/{lesson_one_id}/exercises/reorder",
        headers=auth_header(token),
        json={
            "items": [
                {"id": first["id"], "position": 1},
                {"id": other_lesson_exercise["id"], "position": 2},
            ]
        },
    )
    assert cross_lesson.status_code == 422, cross_lesson.text


async def test_studio_lesson_exercise_content_etag_cas_and_media_disabled(
    async_client,
):
    token, _, _, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_content",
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

    initial = await async_client.get(
        f"/studio/exercises/{exercise_id}/content",
        headers=auth_header(token),
    )
    assert initial.status_code == 200, initial.text
    assert initial.json() == {
        "exercise_id": exercise_id,
        "content_document": {"schema_version": "lesson_document_v1", "blocks": []},
        "media": [],
    }
    initial_etag = initial.headers.get("etag")
    assert initial_etag
    assert initial_etag.startswith('"exercise-content:')

    missing_precondition = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers=auth_header(token),
        json={"content_document": paragraph_document("Missing")},
    )
    assert missing_precondition.status_code == 428, missing_precondition.text

    media = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": initial_etag},
        json={"content_document": media_document()},
    )
    assert media.status_code == 400, media.text

    document = paragraph_document("Saved exercise content")
    saved = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": initial_etag},
        json={"content_document": document},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "exercise_id": exercise_id,
        "content_document": document,
    }
    replacement_etag = saved.headers.get("etag")
    assert replacement_etag
    assert replacement_etag != initial_etag

    stale = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": initial_etag},
        json={"content_document": paragraph_document("Stale")},
    )
    assert stale.status_code == 412, stale.text

    after = await async_client.get(
        f"/studio/exercises/{exercise_id}/content",
        headers=auth_header(token),
    )
    assert after.status_code == 200, after.text
    assert after.json()["content_document"] == document
    assert after.json()["media"] == []
    assert after.headers.get("etag") == replacement_etag
    assert await scalar(
        "select count(*) from app.lesson_contents where lesson_id = %s::uuid",
        (exercise_id,),
    ) == 0


async def test_studio_lesson_exercise_schedule_lock_allows_title_and_content(
    async_client,
):
    token, _, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_lock",
        lesson_specs=[("Lesson", 1)],
    )
    exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Exercise",
        position=1,
    )

    learner_token, learner_id = await register_user(
        async_client,
        f"exercise_lock_learner_{uuid.uuid4().hex[:8]}@example.org",
        display_name="Exercise Learner",
    )
    del learner_token
    await seed_intro_enrollment(course_id, learner_id)

    create_tail_allowed = await async_client.post(
        f"/studio/lessons/{lesson_ids[0]}/exercises",
        headers=auth_header(token),
        json={
            "exercise_title": "Optional tail",
            "unlock_offset_days": 0,
        },
    )
    assert create_tail_allowed.status_code == 200, create_tail_allowed.text
    tail_exercise = create_tail_allowed.json()
    assert tail_exercise["position"] == 2
    assert tail_exercise["unlock_offset_days"] == 0

    insert_between_locked = await async_client.post(
        f"/studio/lessons/{lesson_ids[0]}/exercises",
        headers=auth_header(token),
        json={
            "exercise_title": "Insert between",
            "position": 1,
            "unlock_offset_days": 0,
        },
    )
    assert_schedule_locked(insert_between_locked, course_id)

    nonzero_offset_locked = await async_client.post(
        f"/studio/lessons/{lesson_ids[0]}/exercises",
        headers=auth_header(token),
        json={
            "exercise_title": "Delayed tail",
            "unlock_offset_days": 1,
        },
    )
    assert_schedule_locked(nonzero_offset_locked, course_id)

    timing_locked = await async_client.patch(
        f"/studio/exercises/{exercise['id']}/timing",
        headers=auth_header(token),
        json={"unlock_offset_days": 4},
    )
    assert_schedule_locked(timing_locked, course_id)

    reorder_locked = await async_client.patch(
        f"/studio/lessons/{lesson_ids[0]}/exercises/reorder",
        headers=auth_header(token),
        json={
            "items": [
                {"id": tail_exercise["id"], "position": 1},
                {"id": exercise["id"], "position": 2},
            ]
        },
    )
    assert_schedule_locked(reorder_locked, course_id)

    delete_locked = await async_client.delete(
        f"/studio/exercises/{exercise['id']}",
        headers=auth_header(token),
    )
    assert_schedule_locked(delete_locked, course_id)

    title_allowed = await async_client.patch(
        f"/studio/exercises/{exercise['id']}/structure",
        headers=auth_header(token),
        json={"exercise_title": "Allowed title"},
    )
    assert title_allowed.status_code == 200, title_allowed.text
    assert title_allowed.json()["exercise_title"] == "Allowed title"

    etag = await read_exercise_content_etag(
        async_client,
        token=token,
        exercise_id=str(exercise["id"]),
    )
    content_allowed = await async_client.patch(
        f"/studio/exercises/{exercise['id']}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": paragraph_document("Allowed content")},
    )
    assert content_allowed.status_code == 200, content_allowed.text


async def test_studio_lesson_exercise_delete_cascades_without_touching_lessons(
    async_client,
):
    token, _, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_delete",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Delete me",
        position=1,
    )
    exercise_id = str(exercise["id"])
    etag = await read_exercise_content_etag(
        async_client,
        token=token,
        exercise_id=exercise_id,
    )
    content = await async_client.patch(
        f"/studio/exercises/{exercise_id}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": paragraph_document("Before delete")},
    )
    assert content.status_code == 200, content.text

    deleted = await async_client.delete(
        f"/studio/exercises/{exercise_id}",
        headers=auth_header(token),
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True}
    assert await scalar(
        "select count(*) from app.lesson_exercises where id = %s::uuid",
        (exercise_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_exercise_contents where exercise_id = %s::uuid",
        (exercise_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_exercise_drip_offsets where exercise_id = %s::uuid",
        (exercise_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lessons where course_id = %s::uuid",
        (course_id,),
    ) == 2
    assert await lesson_positions(course_id) == [1, 2]


async def test_phase_2a_correction_remove_tail_lesson_hard_deletes_with_audit(
    async_client,
):
    token, teacher_id, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="phase2a_lesson_remove",
        lesson_specs=[("Lesson 1", 1)],
    )
    # Physical correction is legal while no learner has access to the target.
    assert await scalar(
        "select count(*) from app.course_enrollments where course_id = %s::uuid",
        (course_id,),
    ) == 0
    created_target = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
        json={"lesson_title": "Accidental lesson", "position": 2},
    )
    assert created_target.status_code == 200, created_target.text
    target_lesson_id = str(created_target.json()["id"])

    removed = await async_client.post(
        f"/studio/lessons/{target_lesson_id}/correction-remove",
        headers=auth_header(token),
        json={"reason": "phase 2a correction"},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["hard_deleted"] is True

    course_lessons = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
    )
    assert course_lessons.status_code == 200, course_lessons.text
    assert [item["id"] for item in course_lessons.json()["items"]] == [lesson_ids[0]]

    assert await scalar(
        "select count(*) from app.lessons where id = %s::uuid",
        (target_lesson_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_contents where lesson_id = %s::uuid",
        (target_lesson_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_media where lesson_id = %s::uuid",
        (target_lesson_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_exercises where lesson_id = %s::uuid",
        (target_lesson_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_completions where course_id = %s::uuid",
        (course_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.course_enrollments where course_id = %s::uuid",
        (course_id,),
    ) == 0
    assert await lesson_positions(course_id) == [1]
    assert await removal_audit_actions(
        target_type="lesson",
        target_id=target_lesson_id,
        actor_user_id=teacher_id,
        reason="phase 2a correction",
    ) == ["retired", "hard_deleted"]


async def test_phase_2a_correction_remove_new_lesson_refuses_automatic_learner_access(
    async_client,
):
    token, teacher_id, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="phase2a_lesson_remove_access",
        lesson_specs=[("Lesson 1", 1)],
    )
    await seed_intro_enrollment(course_id, teacher_id)
    created_target = await async_client.post(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
        json={"lesson_title": "New lesson for enrolled learner", "position": 2},
    )
    assert created_target.status_code == 200, created_target.text
    target_lesson_id = str(created_target.json()["id"])
    assert await scalar(
        "select count(*) from app.enrollment_lesson_access "
        "where user_id = %s::uuid and lesson_id = %s::uuid",
        (teacher_id, target_lesson_id),
    ) == 1

    async def facts():
        queries = {
            "lessons": "select to_jsonb(l) from app.lessons l where l.course_id = %s::uuid order by l.id",
            "access": "select to_jsonb(a) from app.enrollment_lesson_access a "
                      "join app.lessons l on l.id = a.lesson_id where l.course_id = %s::uuid "
                      "order by a.user_id, a.lesson_id",
            "enrollments": "select to_jsonb(e) from app.course_enrollments e "
                           "where e.course_id = %s::uuid order by e.id",
            "audit": "select to_jsonb(a) from app.course_content_removal_audit a "
                     "where a.course_id = %s::uuid order by a.id",
        }
        result = {}
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                for key, query in queries.items():
                    await cur.execute(query, (course_id,))
                    result[key] = [row[0] for row in await cur.fetchall()]
        return result

    before = await facts()
    assert len(before["lessons"]) == len(before["access"]) == 2
    assert len(before["enrollments"]) == 1 and before["audit"] == []
    assert before["enrollments"][0]["current_unlock_position"] == 2
    assert all(row["retired"] is False for row in before["lessons"])
    removed = await async_client.post(
        f"/studio/lessons/{target_lesson_id}/correction-remove",
        headers=auth_header(token),
        json={"reason": "phase 2a correction after automatic access"},
    )
    assert removed.status_code == 409, removed.text
    assert removed.json() == {
        "code": "studio_correction_remove_blocked",
        "detail": "studio_correction_remove_blocked",
        "target": "lesson",
        "target_id": target_lesson_id,
        "course_id": course_id,
        "blocked": True,
        "reason_code": "learner_on_target_exists",
    }
    assert await facts() == before
    assert await lesson_positions(course_id) == [1, 2]
    course_lessons = await async_client.get(
        f"/studio/courses/{course_id}/lessons",
        headers=auth_header(token),
    )
    assert course_lessons.status_code == 200, course_lessons.text
    assert [item["id"] for item in course_lessons.json()["items"]] == [lesson_ids[0], target_lesson_id]


async def test_phase_2a_correction_remove_tail_exercise_hard_deletes_with_audit(
    async_client,
):
    token, teacher_id, course_id, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="phase2a_exercise_remove",
        lesson_specs=[("Lesson 1", 1), ("Lesson 2", 2)],
    )
    retained_exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[0],
        title="Retained exercise",
        position=1,
    )
    target_exercise = await create_exercise(
        async_client,
        token=token,
        lesson_id=lesson_ids[1],
        title="Accidental exercise",
        position=1,
    )
    target_exercise_id = str(target_exercise["id"])
    etag = await read_exercise_content_etag(
        async_client,
        token=token,
        exercise_id=target_exercise_id,
    )
    content = await async_client.patch(
        f"/studio/exercises/{target_exercise_id}/content",
        headers={**auth_header(token), "If-Match": etag},
        json={"content_document": paragraph_document("Before correction remove")},
    )
    assert content.status_code == 200, content.text
    await seed_intro_enrollment(course_id, teacher_id)

    removed = await async_client.post(
        f"/studio/exercises/{target_exercise_id}/correction-remove",
        headers=auth_header(token),
        json={"reason": "phase 2a exercise correction"},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["hard_deleted"] is True

    lesson_two_exercises = await async_client.get(
        f"/studio/lessons/{lesson_ids[1]}/exercises",
        headers=auth_header(token),
    )
    assert lesson_two_exercises.status_code == 200, lesson_two_exercises.text
    assert lesson_two_exercises.json() == {"items": []}

    assert await scalar(
        "select count(*) from app.lesson_exercises where id = %s::uuid",
        (target_exercise_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_exercise_contents where exercise_id = %s::uuid",
        (target_exercise_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_exercise_drip_offsets where exercise_id = %s::uuid",
        (target_exercise_id,),
    ) == 0
    assert await scalar(
        "select count(*) from app.lesson_exercises where id = %s::uuid",
        (str(retained_exercise["id"]),),
    ) == 1
    assert await scalar(
        "select count(*) from app.lessons where course_id = %s::uuid",
        (course_id,),
    ) == 2
    assert await scalar(
        "select count(*) from app.lesson_completions where course_id = %s::uuid",
        (course_id,),
    ) == 0
    assert await removal_audit_actions(
        target_type="exercise",
        target_id=target_exercise_id,
        actor_user_id=teacher_id,
        reason="phase 2a exercise correction",
    ) == ["retired", "hard_deleted"]


async def test_studio_lesson_exercise_access_requires_course_owner(async_client):
    owner_token, _, _, lesson_ids = await create_teacher_course_with_lessons(
        async_client,
        email_prefix="exercise_owner",
        lesson_specs=[("Lesson", 1)],
    )
    exercise = await create_exercise(
        async_client,
        token=owner_token,
        lesson_id=lesson_ids[0],
        title="Private",
        position=1,
    )

    other_token, other_user_id = await register_user(
        async_client,
        f"exercise_other_teacher_{uuid.uuid4().hex[:8]}@example.org",
        display_name="Other Teacher",
    )
    await promote_to_teacher(other_user_id)

    list_forbidden = await async_client.get(
        f"/studio/lessons/{lesson_ids[0]}/exercises",
        headers=auth_header(other_token),
    )
    assert list_forbidden.status_code == 403, list_forbidden.text

    append_forbidden = await async_client.post(
        f"/studio/lessons/{lesson_ids[0]}/exercises",
        headers=auth_header(other_token),
        json={"exercise_title": "Otillåten övning"},
    )
    assert append_forbidden.status_code == 403

    content_forbidden = await async_client.get(
        f"/studio/exercises/{exercise['id']}/content",
        headers=auth_header(other_token),
    )
    assert content_forbidden.status_code == 403, content_forbidden.text
