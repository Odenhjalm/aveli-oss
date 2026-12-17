from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest

from app import db
from app.repositories import memberships as memberships_repo

BACKEND_DIR = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_DIR / "app"
SLOTS_DIR = BACKEND_DIR / "supabase" / "baseline_v2_slots"

# The formula's components, in either order, with anything short between them.
_FORMULA = re.compile(
    r"current_unlock_position\s*(<|<=|>|>=)\s*[^;\n]{0,60}max_lesson_position"
    r"|max_lesson_position\s*(<|<=|>|>=)\s*[^;\n]{0,60}current_unlock_position"
)

_FIRST_GUARDED_SLOT = 146


def _guarded_files() -> list[Path]:
    files = [p for p in APP_DIR.rglob("*.py")]
    for p in sorted(SLOTS_DIR.glob("V2_*.sql")):
        try:
            number = int(p.name.split("_")[1])
        except (IndexError, ValueError):
            continue
        if number >= _FIRST_GUARDED_SLOT:
            files.append(p)
    return files


def test_the_intro_completion_formula_exists_nowhere_but_the_derivation():
    offenders: list[str] = []
    for path in _guarded_files():
        source = path.read_text(encoding="utf-8")
        if _FORMULA.search(source):
            offenders.append(str(path.relative_to(BACKEND_DIR.parent)))
    assert offenders == [], (
        "the retired unlock-vs-max formula has reappeared outside "
        "app.intro_enrollment_end_state — a rule written one more time is one "
        f"more place to drift from: {offenders}"
    )


@pytest.mark.anyio("asyncio")
async def test_sql_and_python_membership_predicates_answer_the_same():
    """Five cases, two implementations, one verdict each.

    active → member; canceled with a future expiry → member; canceled with a
    past expiry → not; inactive → not; no row at all → not. The boundary is
    probed one second on each side of now() rather than at the instant itself,
    which would race the clock.
    """
    cases = {
        "active": ("active", None, True),
        "canceled_future": ("canceled", "now() + interval '1 hour'", True),
        "canceled_past": ("canceled", "now() - interval '1 second'", False),
        "inactive": ("inactive", None, False),
        "no_row": (None, None, False),
    }
    user_ids = {name: str(uuid.uuid4()) for name in cases}

    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            for name, (status, expires_sql, _expected) in cases.items():
                if status is None:
                    continue
                await cur.execute(
                    """
                    INSERT INTO app.auth_subjects
                        (user_id, email, onboarding_state, role)
                    VALUES (%s::uuid, %s, 'completed', 'learner')
                    ON CONFLICT (user_id) DO NOTHING
                    """,
                    (user_ids[name], f"mirror-{name}-{user_ids[name][:8]}@example.test"),
                )
                await cur.execute(
                    f"""
                    INSERT INTO app.memberships
                        (membership_id, user_id, status, source,
                         effective_at, expires_at)
                    VALUES
                        (gen_random_uuid(), %s::uuid, %s, 'coupon', now(),
                         {expires_sql or 'NULL'})
                    """,
                    (user_ids[name], status),
                )
            await conn.commit()

            sql_answers = {}
            for name, uid in user_ids.items():
                await cur.execute(
                    "SELECT app.has_active_membership(%s::uuid)", (uid,)
                )
                sql_answers[name] = (await cur.fetchone())[0]

    python_members = set(await memberships_repo.list_current_member_user_ids())
    python_answers = {
        name: uid in python_members for name, uid in user_ids.items()
    }

    expected = {name: case[2] for name, case in cases.items()}
    assert sql_answers == expected, f"SQL disagrees with the cases: {sql_answers}"
    assert python_answers == expected, (
        f"Python disagrees with the cases: {python_answers}"
    )
    assert sql_answers == python_answers

    # Cleanup: test rows in the shared aveli_test database.
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "DELETE FROM app.memberships WHERE user_id = ANY(%s::uuid[])",
                (list(user_ids.values()),),
            )
            await cur.execute(
                "DELETE FROM app.auth_subjects WHERE user_id = ANY(%s::uuid[])",
                (list(user_ids.values()),),
            )
            await conn.commit()
