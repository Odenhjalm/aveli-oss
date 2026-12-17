from __future__ import annotations

from time import perf_counter
from typing import Any
from uuid import uuid4

import pytest

from app import db as app_db
from app.repositories import classrooms as classrooms_repo
from app.services import classroom_projection_service as projection_service
from app.services import home_entry_view_service

from tests.test_llp006_statement_budget import count_checkouts, seed_classroom_form


pytestmark = pytest.mark.anyio("asyncio")


async def seed_home_form(
    *, classroom_count: int, course_count: int
) -> dict[str, Any]:
    """One learner enrolled across `classroom_count` rooms of `course_count`
    courses each, every room owned by the same teacher."""
    first = await seed_classroom_form(course_count=course_count)
    rooms = [first]
    for _ in range(classroom_count - 1):
        rooms.append(
            await seed_classroom_form(
                course_count=course_count,
                learner_id=first["learner_id"],
                teacher_id=first["teacher_id"],
            )
        )
    return {
        "learner_id": first["learner_id"],
        "teacher_id": first["teacher_id"],
        "rooms": rooms,
    }


async def _summaries_per_call(
    *, user_id: str, subject_role: str | None
) -> tuple[list[Any], int, float]:
    """The pre-S9H HOME shape, exactly: the candidate read plus one per-call
    summary per candidate. This is the before-arm of the measurement and of the
    equivalence assertions — it runs the untouched per-call code path."""
    with count_checkouts() as counter:
        started = perf_counter()
        candidates = await classrooms_repo.list_home_classroom_candidate_rows(
            subject_id=user_id,
            limit=12,
        )
        summaries = []
        for candidate in candidates:
            summaries.append(
                await projection_service.read_home_classroom_access_summary(
                    str(candidate.get("classroom_id") or "").strip(),
                    user_id=user_id,
                    subject_role=subject_role,
                    app_entry_allowed=True,
                )
            )
        wall_ms = (perf_counter() - started) * 1000
    return summaries, counter["checkouts"], wall_ms


async def _summaries_batched(
    *, user_id: str, subject_role: str | None
) -> tuple[list[Any], int, float]:
    """The S9H shape: the same candidate read, one facts prefetch for the whole
    set, then the same summaries answering from the facts."""
    with count_checkouts() as counter:
        started = perf_counter()
        candidates = await classrooms_repo.list_home_classroom_candidate_rows(
            subject_id=user_id,
            limit=12,
        )
        facts = await projection_service.build_home_classroom_access_facts(
            user_id=user_id,
            classroom_ids=[
                str(candidate.get("classroom_id") or "").strip()
                for candidate in candidates
            ],
            course_group_ids=[
                str(candidate.get("course_group_id") or "").strip()
                for candidate in candidates
            ],
        )
        summaries = []
        for candidate in candidates:
            summaries.append(
                await projection_service.read_home_classroom_access_summary(
                    str(candidate.get("classroom_id") or "").strip(),
                    user_id=user_id,
                    subject_role=subject_role,
                    app_entry_allowed=True,
                    access_facts=facts,
                )
            )
        wall_ms = (perf_counter() - started) * 1000
    return summaries, counter["checkouts"], wall_ms


def _summary_fields(summary: Any) -> dict[str, Any]:
    assert summary is not None
    return {
        "allowed": summary.access.allowed,
        "role": summary.access.role,
        "reason_code": summary.access.reason_code,
        "authority_source": summary.access.authority_source,
        "visible": summary.visible,
        "routable": summary.routable,
        "authorized_course_count": summary.authorized_course_count,
    }



HOME_STATEMENTS_PER_CLASSROOM = 0
HOME_STATEMENTS_REQUEST_REST = 7
HOME_BUDGET_MARGIN = 0


@pytest.mark.parametrize(
    ("classroom_count", "course_count"),
    [(1, 4), (4, 4), (5, 2)],
)
async def test_home_path_stays_inside_the_statement_budget(
    classroom_count: int, course_count: int
) -> None:
    """The ceiling is independent of both classroom count and family size."""
    form = await seed_home_form(
        classroom_count=classroom_count, course_count=course_count
    )
    _, statements_per_call, _ = await _summaries_per_call(
        user_id=form["learner_id"], subject_role="learner"
    )
    summaries, statements, _ = await _summaries_batched(
        user_id=form["learner_id"], subject_role="learner"
    )
    print(
        f"\n[S9H budget] rooms={classroom_count} courses={course_count}: "
        f"per-call {statements_per_call} -> batched {statements} satser"
    )
    assert len(summaries) == classroom_count
    ceiling = (
        HOME_STATEMENTS_PER_CLASSROOM * classroom_count
        + HOME_STATEMENTS_REQUEST_REST
        + HOME_BUDGET_MARGIN
    )
    assert statements <= ceiling, (
        f"a {classroom_count}-room home evaluation cost {statements} "
        f"statements, over the {ceiling} this path is budgeted — a per-course "
        "or per-classroom read is back in the loop"
    )


async def test_home_cost_does_not_grow_with_family_size() -> None:
    """The N+1 lock: a four-course room must not cost more than a one-course
    room, because every course-keyed fact is read once for the set."""
    one = await seed_home_form(classroom_count=1, course_count=1)
    four = await seed_home_form(classroom_count=1, course_count=4)
    _, statements_one, _ = await _summaries_batched(
        user_id=one["learner_id"], subject_role="learner"
    )
    _, statements_four, _ = await _summaries_batched(
        user_id=four["learner_id"], subject_role="learner"
    )
    assert statements_four <= statements_one, (
        f"home cost grew with family size: {statements_one} for one course, "
        f"{statements_four} for four — a per-course read is back in the loop"
    )


async def test_home_cost_does_not_grow_with_classroom_count() -> None:
    """A classroom-keyed read must not return to the per-room loop."""
    one = await seed_home_form(classroom_count=1, course_count=4)
    four = await seed_home_form(classroom_count=4, course_count=4)
    _, statements_one, _ = await _summaries_batched(
        user_id=one["learner_id"], subject_role="learner"
    )
    _, statements_four, _ = await _summaries_batched(
        user_id=four["learner_id"], subject_role="learner"
    )
    assert statements_four - statements_one == 3 * HOME_STATEMENTS_PER_CLASSROOM, (
        f"three extra rooms cost {statements_four - statements_one} statements, "
        f"not the {3 * HOME_STATEMENTS_PER_CLASSROOM} the documented constant "
        "predicts"
    )


@pytest.mark.parametrize("subject_role", ["learner", "teacher"])
async def test_batched_summaries_are_field_identical_to_per_call(
    subject_role: str,
) -> None:
    """Equivalence, the whole requirement: same fields, room for room, for the
    allowed learner and for the family-owning teacher."""
    form = await seed_home_form(classroom_count=4, course_count=4)
    user_id = (
        form["learner_id"] if subject_role == "learner" else form["teacher_id"]
    )
    per_call, statements_before, wall_before = await _summaries_per_call(
        user_id=user_id, subject_role=subject_role
    )
    batched, statements_after, wall_after = await _summaries_batched(
        user_id=user_id, subject_role=subject_role
    )
    assert len(per_call) == len(batched) == 4
    for before, after in zip(per_call, batched):
        assert _summary_fields(before) == _summary_fields(after)
    assert statements_after < statements_before, (
        "the batched path must cost fewer statements than the per-call path"
    )
    print(
        f"\n[S9H measure] role={subject_role} rooms=4 courses=4: "
        f"per-call {statements_before} satser/{wall_before:.1f} ms -> "
        f"batched {statements_after} satser/{wall_after:.1f} ms"
    )


async def test_denied_subject_is_field_identical_too() -> None:
    """A subject with no enrollment answers denied — identically on both
    paths. The candidate read returns nothing for them, so the denial is
    asserted through the summary directly, facts built for the same groups."""
    form = await seed_home_form(classroom_count=2, course_count=2)
    outsider = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "insert into auth.users (id, email) values (%s::uuid, %s)",
                (outsider, f"llp006-{outsider}@example.test"),
            )
            await cur.execute(
                """
                insert into app.auth_subjects (
                    user_id, email, role, onboarding_state
                )
                values (%s::uuid, %s, 'learner'::app.auth_subject_role, 'completed')
                """,
                (outsider, f"llp006-{outsider}@example.test"),
            )
        await conn.commit()
    groups = [room["course_group_id"] for room in form["rooms"]]
    facts = await projection_service.build_home_classroom_access_facts(
        user_id=outsider,
        classroom_ids=[room["classroom_id"] for room in form["rooms"]],
        course_group_ids=groups,
    )
    for room in form["rooms"]:
        before = await projection_service.read_home_classroom_access_summary(
            room["classroom_id"],
            user_id=outsider,
            subject_role="learner",
            app_entry_allowed=True,
        )
        after = await projection_service.read_home_classroom_access_summary(
            room["classroom_id"],
            user_id=outsider,
            subject_role="learner",
            app_entry_allowed=True,
            access_facts=facts,
        )
        assert _summary_fields(before) == _summary_fields(after)
        assert before.access.allowed is False


@pytest.mark.parametrize("subject_role", ["learner", "teacher"])
async def test_home_projection_payload_is_byte_identical(
    subject_role: str, monkeypatch
) -> None:
    """The payload proof: the whole `_home_classrooms_projection` output,
    serialized, byte for byte. The per-call arm is produced by making the facts
    builder return None — `read_home_classroom_access_summary(access_facts=None)`
    IS the pre-S9H code path, untouched."""
    form = await seed_home_form(classroom_count=4, course_count=4)
    user_id = (
        form["learner_id"] if subject_role == "learner" else form["teacher_id"]
    )

    batched = await home_entry_view_service._home_classrooms_projection(
        user_id=user_id,
        subject_role=subject_role,
    )

    async def _no_facts(**kwargs):
        return None

    monkeypatch.setattr(
        projection_service, "build_home_classroom_access_facts", _no_facts
    )
    per_call = await home_entry_view_service._home_classrooms_projection(
        user_id=user_id,
        subject_role=subject_role,
    )

    batched_bytes = [entry.model_dump_json() for entry in batched]
    per_call_bytes = [entry.model_dump_json() for entry in per_call]
    assert batched_bytes == per_call_bytes
    assert len(batched_bytes) == 4


async def test_the_real_home_projection_runs_on_the_batched_path() -> None:
    """`_home_classrooms_projection` itself — the composition the route runs —
    stays inside the budget and returns every seeded room."""
    form = await seed_home_form(classroom_count=4, course_count=4)
    with count_checkouts() as counter:
        entries = await home_entry_view_service._home_classrooms_projection(
            user_id=form["learner_id"],
            subject_role="learner",
        )
    assert len(entries) == 4
    assert {str(entry.classroom_id) for entry in entries} == {
        str(room["classroom_id"]) for room in form["rooms"]
    }
    ceiling = (
        HOME_STATEMENTS_PER_CLASSROOM * 4
        + HOME_STATEMENTS_REQUEST_REST
        + HOME_BUDGET_MARGIN
    )
    assert counter["checkouts"] <= ceiling, (
        f"the home projection cost {counter['checkouts']} statements, over "
        f"the {ceiling} budgeted"
    )
