import uuid

import pytest

from app import db, repositories
from app.repositories import courses as courses_repo
from ._custom_drip_test_support import ensure_custom_drip_schema


pytestmark = pytest.mark.anyio("asyncio")


NONDECREASING_DETAIL = (
    "Custom drip schedule reorder must keep unlock offsets "
    "nondecreasing by lesson order"
)
FIRST_LESSON_DETAIL = (
    "Custom drip schedule reorder must keep the first lesson at unlock offset 0"
)

I1_SQL = """
with r as (
    select
        cfg.course_id,
        l.id as lesson_id,
        l.position,
        o.unlock_offset_days as off,
        lag(o.unlock_offset_days) over (
            partition by cfg.course_id
            order by l.position, l.id
        ) as prev
    from app.course_custom_drip_configs cfg
    join app.lessons l
      on l.course_id = cfg.course_id
     and l.retired = false
    left join app.course_custom_drip_lesson_offsets o
      on o.lesson_id = l.id
    where cfg.course_id = %s::uuid
)
select 1 from r where off is null or off < prev
"""


@pytest.fixture(autouse=True)
async def _ensure_custom_drip_schema(async_client):
    del async_client
    await ensure_custom_drip_schema()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def register_user(client, email: str, password: str, display_name: str):
    register_resp = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
        },
    )
    assert register_resp.status_code == 201, register_resp.text
    tokens = register_resp.json()
    access_token = tokens["access_token"]

    profile_resp = await client.get("/profiles/me", headers=auth_header(access_token))
    assert profile_resp.status_code == 200, profile_resp.text
    user_id = str(profile_resp.json()["user_id"])
    create_profile_resp = await client.post(
        "/auth/onboarding/create-profile",
        headers=auth_header(access_token),
        json={"display_name": display_name, "bio": None},
    )
    assert create_profile_resp.status_code == 200, create_profile_resp.text
    complete_resp = await client.post(
        "/auth/onboarding/complete",
        headers=auth_header(access_token),
    )
    assert complete_resp.status_code == 200, complete_resp.text
    await repositories.upsert_membership_record(
        user_id,
        status="active",
        source="coupon",
    )
    return access_token, tokens["refresh_token"], user_id


async def promote_to_teacher(user_id: str):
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


async def cleanup_user(user_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("DELETE FROM auth.users WHERE id = %s", (user_id,))
            await conn.commit()


async def cleanup_course_families(teacher_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "DELETE FROM app.course_families WHERE teacher_id = %s::uuid",
                (teacher_id,),
            )
            await conn.commit()


async def cleanup_course_enrollments(course_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "DELETE FROM app.course_enrollments WHERE course_id = %s::uuid",
                (course_id,),
            )
            await conn.commit()


async def create_course_family(async_client, *, token: str, name: str) -> dict:
    response = await async_client.post(
        "/studio/course-families",
        headers=auth_header(token),
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_course(
    async_client, *, token: str, course_group_id: str, slug: str
) -> dict:
    response = await async_client.post(
        "/studio/courses",
        headers=auth_header(token),
        json={
            "title": "Custom Drip Course",
            "slug": slug,
            "course_group_id": course_group_id,
            "price_amount_cents": None,
            "drip_enabled": False,
            "drip_interval_days": None,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_lessons(
    async_client, *, token: str, course_id: str, count: int
) -> list[str]:
    lesson_ids: list[str] = []
    for position in range(1, count + 1):
        response = await async_client.post(
            f"/studio/courses/{course_id}/lessons",
            headers=auth_header(token),
            json={
                "lesson_title": f"Lesson {position}",
                "position": position,
            },
        )
        assert response.status_code == 200, response.text
        lesson_ids.append(str(response.json()["id"]))
    return lesson_ids


def custom_schedule_payload(
    lesson_ids: list[str],
    offsets: list[int],
) -> dict:
    return {
        "mode": "custom_lesson_offsets",
        "custom_schedule": {
            "rows": [
                {
                    "lesson_id": lesson_id,
                    "unlock_offset_days": offset,
                }
                for lesson_id, offset in zip(lesson_ids, offsets, strict=True)
            ]
        },
    }


def reorder_payload(lesson_ids_in_new_order: list[str]) -> dict:
    return {
        "lessons": [
            {"id": lesson_id, "position": position}
            for position, lesson_id in enumerate(lesson_ids_in_new_order, start=1)
        ]
    }


async def seed_first_enrollment(course_id: str, user_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.courses
                   SET required_enrollment_source = 'intro'::app.course_enrollment_source
                 WHERE id = %s::uuid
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


async def read_offset_rows(course_id: str) -> list[dict]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT offsets.lesson_id::text,
                       offsets.unlock_offset_days
                  FROM app.course_custom_drip_lesson_offsets AS offsets
                  JOIN app.lessons AS l
                    ON l.id = offsets.lesson_id
                 WHERE offsets.course_id = %s::uuid
                 ORDER BY l.position ASC, l.id ASC
                """,
                (course_id,),
            )
            return [
                {
                    "lesson_id": str(row[0]),
                    "unlock_offset_days": int(row[1]),
                }
                for row in await cur.fetchall()
            ]


async def read_lesson_positions(course_id: str) -> list[tuple[str, int]]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT id::text, position
                  FROM app.lessons
                 WHERE course_id = %s::uuid
                 ORDER BY position ASC, id ASC
                """,
                (course_id,),
            )
            return [(str(row[0]), int(row[1])) for row in await cur.fetchall()]


async def run_i1_query(course_id: str) -> list[tuple]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(I1_SQL, (course_id,))
            return [tuple(row) for row in await cur.fetchall()]


async def create_custom_drip_course(
    async_client,
    *,
    token: str,
    family_name: str,
    slug_prefix: str,
    offsets: list[int],
) -> tuple[str, list[str]]:
    family = await create_course_family(
        async_client,
        token=token,
        name=family_name,
    )
    course = await create_course(
        async_client,
        token=token,
        course_group_id=family["id"],
        slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
    )
    course_id = str(course["id"])
    lesson_ids = await create_lessons(
        async_client,
        token=token,
        course_id=course_id,
        count=len(offsets),
    )
    write_response = await async_client.put(
        f"/studio/courses/{course_id}/drip-authoring",
        headers=auth_header(token),
        json=custom_schedule_payload(lesson_ids, offsets),
    )
    assert write_response.status_code == 200, write_response.text
    return course_id, lesson_ids


async def test_reorder_moving_low_offset_lesson_last_refused_on_enrolled_course(
    async_client,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"monotonic_guc_teacher_{uuid.uuid4().hex[:8]}@example.com",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)
    _, _, student_id = await register_user(
        async_client,
        f"monotonic_guc_student_{uuid.uuid4().hex[:8]}@example.com",
        password,
        "Student",
    )

    course_id = None

    try:
        course_id, lesson_ids = await create_custom_drip_course(
            async_client,
            token=teacher_token,
            family_name="Monotonic GUC Family",
            slug_prefix="monotonic-guc",
            offsets=[0, 7, 14, 21],
        )
        await seed_first_enrollment(course_id, student_id)
        offsets_before = await read_offset_rows(course_id)
        positions_before = await read_lesson_positions(course_id)

        reorder = await async_client.patch(
            f"/studio/courses/{course_id}/lessons/reorder",
            headers=auth_header(teacher_token),
            json=reorder_payload(
                [lesson_ids[0], lesson_ids[2], lesson_ids[3], lesson_ids[1]]
            ),
        )
        assert reorder.status_code == 422, reorder.text
        assert reorder.json()["detail"] == NONDECREASING_DETAIL

        # The refused reorder must roll back completely.
        assert await read_offset_rows(course_id) == offsets_before
        assert await read_lesson_positions(course_id) == positions_before
    finally:
        if course_id:
            await cleanup_course_enrollments(course_id)
            await async_client.delete(
                f"/studio/courses/{course_id}",
                headers=auth_header(teacher_token),
            )
        await cleanup_course_families(teacher_id)
        await cleanup_user(student_id)
        await cleanup_user(teacher_id)


async def test_reorder_preserving_monotonicity_passes_and_keeps_identity_offsets(
    async_client,
):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"monotonic_ok_teacher_{uuid.uuid4().hex[:8]}@example.com",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    course_id = None

    try:
        course_id, lesson_ids = await create_custom_drip_course(
            async_client,
            token=teacher_token,
            family_name="Monotonic OK Family",
            slug_prefix="monotonic-ok",
            offsets=[0, 7, 7, 14],
        )

        reorder = await async_client.patch(
            f"/studio/courses/{course_id}/lessons/reorder",
            headers=auth_header(teacher_token),
            json=reorder_payload(
                [lesson_ids[0], lesson_ids[2], lesson_ids[1], lesson_ids[3]]
            ),
        )
        assert reorder.status_code == 200, reorder.text
        assert reorder.json() == {"ok": True}

        assert await read_lesson_positions(course_id) == [
            (lesson_ids[0], 1),
            (lesson_ids[2], 2),
            (lesson_ids[1], 3),
            (lesson_ids[3], 4),
        ]
        # Offsets stay bound to lesson_id, in the new position order.
        assert await read_offset_rows(course_id) == [
            {"lesson_id": lesson_ids[0], "unlock_offset_days": 0},
            {"lesson_id": lesson_ids[2], "unlock_offset_days": 7},
            {"lesson_id": lesson_ids[1], "unlock_offset_days": 7},
            {"lesson_id": lesson_ids[3], "unlock_offset_days": 14},
        ]
    finally:
        if course_id:
            await async_client.delete(
                f"/studio/courses/{course_id}",
                headers=auth_header(teacher_token),
            )
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)


async def test_reorder_placing_positive_offset_lesson_first_refused(async_client):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"monotonic_first_teacher_{uuid.uuid4().hex[:8]}@example.com",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    course_id = None

    try:
        course_id, lesson_ids = await create_custom_drip_course(
            async_client,
            token=teacher_token,
            family_name="Monotonic First Family",
            slug_prefix="monotonic-first",
            offsets=[0, 7, 14, 21],
        )
        offsets_before = await read_offset_rows(course_id)
        positions_before = await read_lesson_positions(course_id)

        reorder = await async_client.patch(
            f"/studio/courses/{course_id}/lessons/reorder",
            headers=auth_header(teacher_token),
            json=reorder_payload(
                [lesson_ids[1], lesson_ids[0], lesson_ids[2], lesson_ids[3]]
            ),
        )
        assert reorder.status_code == 422, reorder.text
        assert reorder.json()["detail"] == FIRST_LESSON_DETAIL

        assert await read_offset_rows(course_id) == offsets_before
        assert await read_lesson_positions(course_id) == positions_before
    finally:
        if course_id:
            await async_client.delete(
                f"/studio/courses/{course_id}",
                headers=auth_header(teacher_token),
            )
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)


async def test_position_patch_breaking_monotonicity_refused(async_client):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"monotonic_patch_teacher_{uuid.uuid4().hex[:8]}@example.com",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    course_id = None

    try:
        # No enrollment: the schedule lock does not apply, so this is exactly
        # the door through which a raw position patch used to reach the DB
        # without any monotonicity validation.
        course_id, lesson_ids = await create_custom_drip_course(
            async_client,
            token=teacher_token,
            family_name="Monotonic Patch Family",
            slug_prefix="monotonic-patch",
            offsets=[0, 7, 14, 21],
        )
        offsets_before = await read_offset_rows(course_id)
        positions_before = await read_lesson_positions(course_id)

        patch = await async_client.patch(
            f"/studio/lessons/{lesson_ids[1]}/structure",
            headers=auth_header(teacher_token),
            json={"position": 5},
        )
        assert patch.status_code == 422, patch.text
        assert patch.json()["detail"] == NONDECREASING_DETAIL

        # The refused patch must roll back completely.
        assert await read_offset_rows(course_id) == offsets_before
        assert await read_lesson_positions(course_id) == positions_before
    finally:
        if course_id:
            await async_client.delete(
                f"/studio/courses/{course_id}",
                headers=auth_header(teacher_token),
            )
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)


async def test_i1_invariant_holds_after_legal_operations(async_client):
    password = "Passw0rd!"
    teacher_token, _, teacher_id = await register_user(
        async_client,
        f"monotonic_i1_teacher_{uuid.uuid4().hex[:8]}@example.com",
        password,
        "Teacher",
    )
    await promote_to_teacher(teacher_id)

    course_id = None

    try:
        course_id, lesson_ids = await create_custom_drip_course(
            async_client,
            token=teacher_token,
            family_name="Monotonic I1 Family",
            slug_prefix="monotonic-i1",
            offsets=[0, 7, 14, 21],
        )

        # Legal operation 1: create a fifth lesson; the default offset rule
        # gives it the preceding lesson's offset (21).
        create_response = await async_client.post(
            f"/studio/courses/{course_id}/lessons",
            headers=auth_header(teacher_token),
            json={
                "lesson_title": "Lesson 5",
                "position": 5,
            },
        )
        assert create_response.status_code == 200, create_response.text
        fifth_lesson_id = str(create_response.json()["id"])
        all_lesson_ids = [*lesson_ids, fifth_lesson_id]

        # Legal operation 2: full schedule replace through the PUT validator.
        replace_response = await async_client.put(
            f"/studio/courses/{course_id}/drip-authoring",
            headers=auth_header(teacher_token),
            json=custom_schedule_payload(all_lesson_ids, [0, 7, 14, 21, 21]),
        )
        assert replace_response.status_code == 200, replace_response.text

        reorder = await async_client.patch(
            f"/studio/courses/{course_id}/lessons/reorder",
            headers=auth_header(teacher_token),
            json=reorder_payload(
                [
                    all_lesson_ids[0],
                    all_lesson_ids[1],
                    all_lesson_ids[2],
                    all_lesson_ids[4],
                    all_lesson_ids[3],
                ]
            ),
        )
        assert reorder.status_code == 200, reorder.text
        assert reorder.json() == {"ok": True}

        assert await run_i1_query(course_id) == []
    finally:
        if course_id:
            await async_client.delete(
                f"/studio/courses/{course_id}",
                headers=auth_header(teacher_token),
            )
        await cleanup_course_families(teacher_id)
        await cleanup_user(teacher_id)
