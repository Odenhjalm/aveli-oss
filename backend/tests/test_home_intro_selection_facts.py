"""Home's intro projection reuses facts without changing selection authority."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app import db
from app.repositories import courses as courses_repo
from app.services import courses_service
from app.services import home_entry_view_service as home
from app.services import intro_course_progression_service as progression
from tests.test_course_read_access_contract import _FakeCursor, _FakePool
from tests.test_home_entry_view import _insert_auth_subject, _insert_course


pytestmark = pytest.mark.anyio("asyncio")

_USER = "10000000-0000-4000-8000-000000000001"
_OWN = "000000-0000-4000-8000-000000000001"
_NEXT = "000000-0000-4000-8000-000000000002"
_REACH_ONLY = "000000-0000-4000-8000-000000000003"
_TEACHER = "30000000-0000-4000-8000-000000000001"
_OTHER_TEACHER = "30000000-0000-4000-8000-000000000002"
_ENROLLMENT = "40000000-0000-4000-8000-000000000001"
_LESSON = "50000000-0000-4000-8000-000000000001"
_FIELDS = ("id", "slug", "title", "teacher_id", "required_enrollment_source")


class _FrozenMeta(type):
    def __instancecheck__(cls, value):
        return isinstance(value, datetime)


class _FrozenDatetime(datetime, metaclass=_FrozenMeta):
    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 10, 8, 12, tzinfo=timezone.utc)
        return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)


class _LegacyIntroFacts:
    """The pre-change reads: every consumer loads its own original facts."""

    def __init__(self, *, user_id):
        self.user_id = user_id

    async def progress_rows(self, *, user_id):
        assert user_id == self.user_id
        return await courses_repo.list_intro_selection_progress_rows(user_id=self.user_id)

    async def selection_state(self, *, user_id):
        assert user_id == self.user_id
        return await progression.read_intro_selection_state(user_id=self.user_id)


def _progress(*, locked=False, completed=False):
    return {
        "enrollment_id": _ENROLLMENT,
        "course_id": _OWN,
        "course_slug": "own-intro",
        "course_title": "Min introduktionskurs",
        "teacher_id": _TEACHER,
        "has_incomplete_drip": locked,
        "selection_blocked_until_latest": None,
        "lesson_count": 3,
        "completed_lesson_count": 3 if completed else 1,
    }


def _course(course_id, *, teacher_id=_OTHER_TEACHER, source="intro"):
    return {
        "id": course_id,
        "slug": f"course-{course_id}",
        "title": "Valbar kurs",
        "teacher_id": teacher_id,
        "required_enrollment_source": source,
        "description": "Only the full catalog needs this.",
        "cover": {"resolved_url": "https://example.test/cover.jpg"},
    }


@pytest.mark.parametrize(
    "scenario",
    ["locked", "selection", "explore", "reserve", "empty", "next_step", "reach_only"],
)
async def test_home_intro_facts_preserve_frozen_timeline_and_read_each_fact_once(
    monkeypatch, scenario,
):
    counts = Counter()
    locked = scenario in {"locked", "next_step"}
    rows = [] if scenario in {"selection", "empty", "reach_only"} else [
        _progress(locked=locked, completed=scenario in {"explore", "reserve"})
    ]
    catalog = [_course(_OWN), _course(_REACH_ONLY)]
    if scenario not in {"reserve", "empty"}:
        catalog.append(_course(_NEXT))
    # Purchased courses are catalog-visible but never intro choices.
    catalog.append(_course("000000-0000-4000-8000-000000000004", source="purchase"))

    async def progress_rows(**kwargs):
        assert kwargs["user_id"] == _USER
        counts["progress"] += 1
        return rows

    async def held(**kwargs):
        assert kwargs["user_id"] == _USER
        counts["held"] += 1
        return [_OWN, _REACH_ONLY]

    async def full_catalog(**kwargs):
        counts["full_catalog"] += 1
        return catalog

    async def lean_catalog():
        counts["lean_catalog"] += 1
        return [{key: row[key] for key in _FIELDS} for row in catalog
                if row["required_enrollment_source"] == "intro"]

    async def none(**kwargs):
        return []

    async def forbidden_cover(*args, **kwargs):
        raise AssertionError("Home intro decisions must not resolve covers")

    monkeypatch.setattr(home, "datetime", _FrozenDatetime)
    monkeypatch.setattr(courses_repo, "list_intro_selection_progress_rows", progress_rows)
    monkeypatch.setattr(courses_repo, "list_learner_intro_course_ids", held)
    monkeypatch.setattr(courses_service, "list_public_courses", full_catalog)
    monkeypatch.setattr(courses_repo, "list_home_intro_selection_candidates", lean_catalog)
    monkeypatch.setattr(courses_service, "attach_course_cover_read_contract", forbidden_cover)
    monkeypatch.setattr(home, "_home_next_lesson_release_events", none)
    monkeypatch.setattr(home, "_intro_completion_special_offer_celestial_events", none)
    monkeypatch.setattr(home.celestial_gathering_timeline_service, "list_celestial_gathering_events", none)
    candidate = None
    if scenario == "next_step":
        candidate = {
            **_progress(locked=True), "lesson_id": _LESSON,
            "lesson_title": "Nästa steg", "lesson_ordinal": 2,
        }

    facts_type = progression.HomeIntroSelectionFacts
    monkeypatch.setattr(progression, "HomeIntroSelectionFacts", _LegacyIntroFacts)
    before = await home._celestial_timeline_projection(_USER, intro_next_step_candidate=candidate)
    legacy_counts = counts.copy()
    counts.clear()
    monkeypatch.setattr(progression, "HomeIntroSelectionFacts", facts_type)
    after = await home._celestial_timeline_projection(_USER, intro_next_step_candidate=candidate)

    assert after.model_dump_json() == before.model_dump_json()
    assert counts["progress"] == 1
    assert legacy_counts["progress"] > counts["progress"]
    assert counts["full_catalog"] == 0
    assert counts["held"] == counts["lean_catalog"] == (0 if locked else 1)
    if locked:
        assert all(event.source_authority != "intro_selection_state" for event in after.events)
    elif scenario in {"selection", "reach_only"}:
        assert after.events[0].payload["intro_selection"]["eligible_course_count"] == 1
    elif scenario == "explore":
        assert after.events[0].payload["selectable_course_count"] == 1


async def test_home_intro_facts_do_not_survive_a_request_or_cross_subjects(monkeypatch):
    calls = []
    rows_by_user = {_USER: [], "another-user": [_progress(locked=True)]}

    async def progress_rows(*, user_id):
        calls.append(user_id)
        return rows_by_user[user_id]

    async def empty(**kwargs):
        return []

    monkeypatch.setattr(courses_repo, "list_intro_selection_progress_rows", progress_rows)
    monkeypatch.setattr(courses_repo, "list_learner_intro_course_ids", empty)
    monkeypatch.setattr(courses_repo, "list_home_intro_selection_candidates", empty)
    first = progression.HomeIntroSelectionFacts(user_id=_USER)
    assert (await first.selection_state(user_id=_USER))["selection_locked"] is False
    assert await first.progress_rows(user_id=_USER) == []
    rows_by_user[_USER] = [_progress(locked=True)]
    second = progression.HomeIntroSelectionFacts(user_id=_USER)
    other = progression.HomeIntroSelectionFacts(user_id="another-user")
    assert (await second.selection_state(user_id=_USER))["selection_locked"] is True
    assert (await other.selection_state(user_id="another-user"))["selection_locked"] is True
    assert calls == [_USER, _USER, "another-user"]


@pytest.mark.parametrize("consumer", ["explore", "selection", "reserve"])
@pytest.mark.parametrize("warmed", [False, True])
async def test_home_intro_facts_refuse_a_different_subject(monkeypatch, consumer, warmed):
    reads = []

    async def progress_rows(*, user_id):
        reads.append(user_id)
        return [_progress(locked=True)]

    monkeypatch.setattr(courses_repo, "list_intro_selection_progress_rows", progress_rows)
    facts = progression.HomeIntroSelectionFacts(user_id=_USER)
    if warmed:
        await facts.selection_state(user_id=_USER)
    with pytest.raises(AttributeError):
        facts.user_id = "another-user"
    kwargs = {"generated_at": _FrozenDatetime.now(timezone.utc), "intro_facts": facts}
    with pytest.raises(ValueError, match="different subject"):
        if consumer == "explore":
            await home.intro_exploration_recommendation_service.read_intro_explore_recommendation(
                user_id="another-user", **kwargs,
            )
        elif consumer == "selection":
            await home._intro_selection_available_celestial_event("another-user", **kwargs)
        else:
            await home._home_intro_course_entry_fallback_event(user_id="another-user", **kwargs)
    assert reads == ([_USER] if warmed else [])


async def test_home_intro_candidate_query_keeps_exact_discovery_policy(monkeypatch):
    cursor = _FakeCursor()
    monkeypatch.setattr(courses_repo, "pool", _FakePool(cursor))
    await courses_repo.list_public_course_discovery(required_enrollment_source="intro")
    await courses_repo.list_home_intro_selection_candidates()
    full, lean = cursor.executed
    assert full[0].split(" from app.course_discovery_surface", 1)[1] == lean[0].split(
        " from app.course_discovery_surface", 1
    )[1]
    assert full[1] == lean[1] == ("intro",)
    projection = lean[0].split(" from app.course_discovery_surface", 1)[0]
    assert "cover" not in projection
    assert "description" not in projection
    assert "limit" not in lean[0].lower()


async def test_home_intro_candidate_rows_match_real_catalog_membership():
    """Compare both projections against visible and ineligible DB fixtures."""
    teacher = str(uuid4())
    family = str(uuid4())
    await _insert_auth_subject(user_id=teacher, email=f"home-lean-{teacher}@example.test", role="teacher")
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into app.course_families (id, teacher_id, name) values (%s, %s, %s)",
            (family, teacher, "Home lean candidates"),
        )
    cases = ["free", "sellable", "hidden", "unready", "paid_unsellable", "purchase"]
    ids = {}
    for position, case in enumerate(cases):
        course = await _insert_course(
            teacher_id=teacher, course_group_id=family, group_position=position,
            title=f"Home lean {case}",
            required_enrollment_source="purchase" if case == "purchase" else "intro",
        )
        ids[case] = course["id"]
        async with db.pool.connection() as conn:
            await conn.execute(
                "insert into app.course_public_content (course_id, short_description, description) "
                "values (%s, 'Intro', %s) on conflict (course_id) do update "
                "set description=excluded.description",
                (course["id"], "Discovery eligibility fixture"),
            )
            if case == "hidden":
                await conn.execute("update app.courses set visibility='private' where id=%s", (course["id"],))
            elif case == "unready":
                await conn.execute("update app.courses set visibility='private', content_ready=false where id=%s", (course["id"],))
            elif case == "paid_unsellable":
                await conn.execute("update app.courses set price_amount_cents=1000 where id=%s", (course["id"],))
            elif case == "sellable":
                await conn.execute(
                    "update app.courses set sellable=true, price_amount_cents=1000, "
                    "stripe_product_id=%s, active_stripe_price_id=%s where id=%s",
                    (f"prod_home_lean_{course['id']}", f"price_home_lean_{course['id']}", course["id"]),
                )
    owned = set(ids.values())
    full = [row for row in await courses_service.list_public_courses()
            if str(row["id"]) in owned and row["required_enrollment_source"] == "intro"]
    lean = [row for row in await courses_repo.list_home_intro_selection_candidates()
            if str(row["id"]) in owned]
    assert lean == [{key: row[key] for key in _FIELDS} for row in full]
    assert {str(row["id"]) for row in lean} == {ids["free"], ids["sellable"]}
