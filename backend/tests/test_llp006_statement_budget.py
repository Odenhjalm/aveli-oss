from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from typing import Any
from uuid import uuid4

import pytest

from app import db as app_db
from app.repositories import classroom_conversations as conversation_repo
from app.services import classroom_live_projection_service as live_service
from app.services import classroom_projection_service as projection_service


pytestmark = pytest.mark.anyio("asyncio")


# --- The counter --------------------------------------------------------------


@contextmanager
def count_checkouts():
    """Counts pooled connection checkouts — h05's unit, one per statement.

    Patched on the pool **object**, not on a module attribute, so it counts
    every repository regardless of how each one imported the pool.
    """
    counter: dict[str, int] = {"checkouts": 0}
    original = app_db.pool.connection

    @asynccontextmanager
    async def counting(*args: Any, **kwargs: Any):
        counter["checkouts"] += 1
        async with original(*args, **kwargs) as conn:
            yield conn

    app_db.pool.connection = counting  # type: ignore[method-assign]
    try:
        yield counter
    finally:
        app_db.pool.connection = original  # type: ignore[method-assign]


# --- The seeded classroom form ------------------------------------------------


async def seed_cover(course_id: str) -> None:
    """Give one course a resolvable cover — the shape a real course has."""
    media_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                insert into app.media_assets (
                    id, media_type, purpose, original_object_path,
                    ingest_format, playback_object_path, playback_format, state
                ) values (
                    %s::uuid, 'image'::app.media_type,
                    'course_cover'::app.media_purpose,
                    %s, 'jpg', %s, 'jpg', 'ready'::app.media_state
                )
                """,
                (
                    media_id,
                    f"covers/{media_id}.jpg",
                    f"covers/{media_id}-play.jpg",
                ),
            )
            await cur.execute(
                "update app.courses set cover_media_id = %s::uuid where id = %s::uuid",
                (media_id, course_id),
            )
        await conn.commit()


async def seed_classroom_form(
    *,
    course_count: int,
    learner_id: str | None = None,
    teacher_id: str | None = None,
) -> dict[str, Any]:
    reuse_teacher = teacher_id is not None
    reuse_learner = learner_id is not None
    teacher_id = teacher_id or str(uuid4())
    learner_id = learner_id or str(uuid4())
    course_group_id = str(uuid4())
    classroom_id = str(uuid4())
    course_ids: list[str] = []

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            for subject_id, role, reuse in (
                (teacher_id, "teacher", reuse_teacher),
                (learner_id, "learner", reuse_learner),
            ):
                if reuse:
                    continue
                await cur.execute(
                    "insert into auth.users (id, email) values (%s::uuid, %s)",
                    (subject_id, f"llp006-{subject_id}@example.test"),
                )
                await cur.execute(
                    """
                    insert into app.auth_subjects (
                        user_id, email, role, onboarding_state
                    )
                    values (%s::uuid, %s, %s::app.auth_subject_role, 'completed')
                    """,
                    (subject_id, f"llp006-{subject_id}@example.test", role),
                )
            await cur.execute(
                "insert into app.course_families (id, name, teacher_id) "
                "values (%s::uuid, %s, %s::uuid)",
                (course_group_id, f"LLP-006 {course_group_id}", teacher_id),
            )
            for position in range(course_count):
                course_id = str(uuid4())
                course_ids.append(course_id)
                await cur.execute(
                    """
                    insert into app.courses (
                        id, teacher_id, title, slug, course_group_id,
                        group_position, visibility, content_ready, sellable,
                        drip_enabled, required_enrollment_source,
                        price_amount_cents, price_currency,
                        stripe_product_id, active_stripe_price_id
                    )
                    values (
                        %s::uuid, %s::uuid, %s, %s, %s::uuid, %s,
                        'public'::app.course_visibility, true, true, false,
                        'purchase'::app.course_enrollment_source, 10000, 'sek',
                        %s, %s
                    )
                    """,
                    (
                        course_id,
                        teacher_id,
                        f"LLP-006 kurs {position + 1}",
                        f"llp006-{course_id}",
                        course_group_id,
                        position,
                        f"prod_llp006_{course_id}",
                        f"price_llp006_{course_id}",
                    ),
                )
                await cur.execute(
                    """
                    insert into app.course_public_content (
                        course_id, short_description, description
                    )
                    values (%s::uuid, %s, %s)
                    on conflict (course_id) do update
                       set short_description = excluded.short_description,
                           description = excluded.description
                    """,
                    (course_id, "Kort beskrivning.", "Backend-ägd beskrivning."),
                )
                for lesson_position in range(1, 4):
                    lesson_id = str(uuid4())
                    await cur.execute(
                        """
                        insert into app.lessons (
                            id, course_id, lesson_title, position
                        )
                        values (%s::uuid, %s::uuid, %s, %s)
                        """,
                        (lesson_id, course_id, f"Lektion {lesson_position}", lesson_position),
                    )
                # Enrollments exist only through the canonical function — a
                # database trigger refuses a direct insert, and rightly.
                await cur.execute(
                    """
                    select id from app.canonical_create_course_enrollment(
                        %s::uuid,
                        %s::uuid,
                        %s::uuid,
                        'purchase'::app.course_enrollment_source,
                        clock_timestamp()
                    )
                    """,
                    (str(uuid4()), learner_id, course_id),
                )
            await cur.execute(
                """
                insert into app.classrooms (
                    id, course_group_id, owner_subject_id,
                    created_by_subject_id, lifecycle_status
                )
                values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
                """,
                (classroom_id, course_group_id, teacher_id, teacher_id),
            )
            for subject_id, role in ((teacher_id, "teacher"), (learner_id, "learner")):
                await cur.execute(
                    """
                    insert into app.classroom_participants (
                        id, classroom_id, subject_id, participant_role,
                        participant_status, created_by_subject_id
                    )
                    values (%s::uuid, %s::uuid, %s::uuid, %s, 'active', %s::uuid)
                    """,
                    (str(uuid4()), classroom_id, subject_id, role, teacher_id),
                )
        await conn.commit()
        await conversation_repo.ensure_classroom_conversation_identity(
            classroom_id=classroom_id,
            conn=conn,
        )
        await conn.commit()

    return {
        "teacher_id": teacher_id,
        "learner_id": learner_id,
        "course_group_id": course_group_id,
        "classroom_id": classroom_id,
        "course_ids": course_ids,
    }


async def measure(*, course_count: int, with_covers: bool = False) -> dict[str, int]:
    ids = await seed_classroom_form(course_count=course_count)
    if with_covers:
        for course_id in ids["course_ids"]:
            await seed_cover(course_id)

    with count_checkouts() as poll_counter:
        live = await live_service.read_live_state_for_subject(
            ids["classroom_id"],
            user_id=ids["learner_id"],
            subject_role="learner",
        )
    assert live is not None, "the poll must resolve for the seeded learner"

    with count_checkouts() as entry_counter:
        view = await projection_service.read_classroom_entry_view(
            ids["classroom_id"],
            user_id=ids["learner_id"],
            subject_role="learner",
        )
    assert view is not None, "the entry view must compose for the seeded learner"
    assert len(view.authorized_courses) == course_count, (
        "every seeded course must be authorized — a budget measured on a "
        "denied room measures nothing"
    )

    return {
        "poll": poll_counter["checkouts"],
        "entry_view": entry_counter["checkouts"],
    }


# --- The ceilings -------------------------------------------------------------
#
# Measured locally at the end of P7c against the seeded forms below:
#
#     form        poll   entry view
#     1 course      11           18
#     4 courses     11           18
#
# The ceilings are those numbers plus a margin written here rather than folded
# into the constant, so that a future reader can see how much room was left and
# why. The margin is small on purpose: it is meant to absorb a legitimately new
# read, not to hide the return of a loop.

POLL_STATEMENT_CEILING = 13  # measured 11, margin 2
ENTRY_VIEW_STATEMENT_CEILING = 21  # measured 18, margin 3


@pytest.mark.parametrize("course_count", [1, 4])
async def test_hot_paths_stay_inside_the_statement_budget(course_count: int) -> None:
    """The ceiling itself — what a poll and an entry view may cost."""
    counts = await measure(course_count=course_count)

    assert counts["poll"] <= POLL_STATEMENT_CEILING, (
        f"a {course_count}-course poll cost {counts['poll']} statements, over "
        f"the {POLL_STATEMENT_CEILING} this path is budgeted — every learner in "
        "the room runs this every five seconds"
    )
    assert counts["entry_view"] <= ENTRY_VIEW_STATEMENT_CEILING, (
        f"a {course_count}-course entry view cost {counts['entry_view']} "
        f"statements, over the {ENTRY_VIEW_STATEMENT_CEILING} this path is "
        "budgeted — this is the term that prices the go-live burst"
    )


async def test_cost_does_not_grow_with_the_number_of_courses() -> None:
    one = await measure(course_count=1)
    four = await measure(course_count=4)

    assert four["poll"] <= one["poll"], (
        f"poll cost grew with course count: {one['poll']} for one course, "
        f"{four['poll']} for four — a per-course read is back in the loop"
    )
    assert four["entry_view"] <= one["entry_view"], (
        f"entry-view cost grew with course count: {one['entry_view']} for one "
        f"course, {four['entry_view']} for four — a per-course read is back in "
        "the loop"
    )


# The cover term, measured rather than left out of the picture: 2 statements per
# course that has one — one resolving it for the course row in the access read,
# one resolving it again for the entry composition's cover projection. Measured
# on the same forms: poll 11 → 19 and entry view 18 → 26 for four covered
# courses, i.e. exactly 2 per course on each path.
COVER_STATEMENTS_PER_COURSE = 2


async def test_the_per_course_cover_term_is_bounded_and_named() -> None:
    bare = await measure(course_count=4)
    covered = await measure(course_count=4, with_covers=True)

    expected = 4 * COVER_STATEMENTS_PER_COURSE
    assert covered["poll"] - bare["poll"] == expected, (
        f"covers cost {covered['poll'] - bare['poll']} extra poll statements "
        f"for four courses, not the {expected} this term is known to be"
    )
    assert covered["entry_view"] - bare["entry_view"] == expected, (
        f"covers cost {covered['entry_view'] - bare['entry_view']} extra "
        f"entry-view statements for four courses, not the expected {expected}"
    )
