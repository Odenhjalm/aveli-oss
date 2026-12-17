from __future__ import annotations

from typing import Any

import pytest

from app.services import special_offer_course_dependency_guard as guard


pytestmark = pytest.mark.anyio("asyncio")

COURSE_ID = "00000000-0000-0000-0000-000000000101"
OFFER_ID = "00000000-0000-0000-0000-000000000201"
GENERATION_ID = "00000000-0000-0000-0000-000000000301"


class _FakeConnectionContext:
    async def __aenter__(self):
        return _FakeConnection()

    async def __aexit__(self, exc_type, exc, tb):
        return None


class _FakeConnection:
    async def commit(self):
        return None

    async def rollback(self):
        return None


class _FakePool:
    def connection(self):
        return _FakeConnectionContext()


async def test_course_without_active_offer_dependency_allows_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())

    async def fake_affected_offer_rows(conn: Any, course_ids):
        del conn, course_ids
        return []

    monkeypatch.setattr(guard, "_affected_offer_rows", fake_affected_offer_rows)

    plan = await guard.require_course_dependency_confirmation(
        course_id=COURSE_ID,
        mutation_kind="lesson_title_change",
        confirmation_hash=None,
        mutation_fingerprint={"lesson_id": "lesson-1"},
    )

    assert plan.confirmed is True
    assert plan.requires_invalidation is False
    assert plan.affected_offers == ()


async def test_active_offer_dependency_requires_confirmation_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())

    async def fake_affected_offer_rows(conn: Any, course_ids):
        del conn, course_ids
        return [{"course_id": COURSE_ID, "special_offer_id": OFFER_ID}]

    async def fake_enrich(conn: Any, offer):
        del conn
        return {
            "special_offer_id": offer["special_offer_id"],
            "title": "Vit Magi",
            "course_id": offer["course_id"],
            "lifecycle_status": "active",
            "sellable": True,
            "prepared": True,
            "current_package_description_input_hash": "a" * 64,
            "current_binding_generation_id": GENERATION_ID,
            "current_binding_input_hash": "b" * 64,
        }

    monkeypatch.setattr(guard, "_affected_offer_rows", fake_affected_offer_rows)
    monkeypatch.setattr(
        guard,
        "_enrich_offer_with_package_description_state",
        fake_enrich,
    )

    with pytest.raises(guard.SpecialOfferCourseDependencyError) as exc_info:
        await guard.require_course_dependency_confirmation(
            course_id=COURSE_ID,
            mutation_kind="lesson_title_change",
            confirmation_hash=None,
            mutation_fingerprint={
                "lesson_id": "00000000-0000-0000-0000-000000000401",
                "lesson_title": "Möt din egen magiker",
            },
        )

    detail = exc_info.value.detail
    assert detail["error_code"] == guard.ERROR_CODE
    assert detail["confirmation_status"] == "missing"
    assert detail["affected_offer_ids"] == [OFFER_ID]
    assert detail["affected_course_id"] == COURSE_ID
    assert detail["mutation_kind"] == "lesson_title_change"
    assert len(detail["confirmation_plan_hash"]) == 64


async def test_valid_confirmation_hash_allows_confirmed_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())

    async def fake_affected_offer_rows(conn: Any, course_ids):
        del conn, course_ids
        return [{"course_id": COURSE_ID, "special_offer_id": OFFER_ID}]

    async def fake_enrich(conn: Any, offer):
        del conn
        return {
            "special_offer_id": offer["special_offer_id"],
            "title": "Vit Magi",
            "course_id": offer["course_id"],
            "lifecycle_status": "active",
            "sellable": True,
            "prepared": True,
            "current_package_description_input_hash": "a" * 64,
            "current_binding_generation_id": GENERATION_ID,
            "current_binding_input_hash": "b" * 64,
        }

    monkeypatch.setattr(guard, "_affected_offer_rows", fake_affected_offer_rows)
    monkeypatch.setattr(
        guard,
        "_enrich_offer_with_package_description_state",
        fake_enrich,
    )
    fingerprint = {"lesson_id": "00000000-0000-0000-0000-000000000401"}
    with pytest.raises(guard.SpecialOfferCourseDependencyError) as exc_info:
        await guard.require_course_dependency_confirmation(
            course_id=COURSE_ID,
            mutation_kind="lesson_title_change",
            confirmation_hash=None,
            mutation_fingerprint=fingerprint,
        )
    plan_hash = exc_info.value.detail["confirmation_plan_hash"]

    plan = await guard.require_course_dependency_confirmation(
        course_id=COURSE_ID,
        mutation_kind="lesson_title_change",
        confirmation_hash=plan_hash,
        mutation_fingerprint=fingerprint,
    )

    assert plan.confirmed is True
    assert plan.requires_invalidation is True
    assert plan.confirmation_plan_hash == plan_hash


async def test_wrong_confirmation_hash_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())

    async def fake_affected_offer_rows(conn: Any, course_ids):
        del conn, course_ids
        return [{"course_id": COURSE_ID, "special_offer_id": OFFER_ID}]

    async def fake_enrich(conn: Any, offer):
        del conn
        return {
            "special_offer_id": offer["special_offer_id"],
            "title": "Vit Magi",
            "course_id": offer["course_id"],
            "lifecycle_status": "active",
            "sellable": True,
            "prepared": True,
            "current_package_description_input_hash": "a" * 64,
            "current_binding_generation_id": GENERATION_ID,
            "current_binding_input_hash": "b" * 64,
        }

    monkeypatch.setattr(guard, "_affected_offer_rows", fake_affected_offer_rows)
    monkeypatch.setattr(
        guard,
        "_enrich_offer_with_package_description_state",
        fake_enrich,
    )

    with pytest.raises(guard.SpecialOfferCourseDependencyError) as exc_info:
        await guard.require_course_dependency_confirmation(
            course_id=COURSE_ID,
            mutation_kind="lesson_title_change",
            confirmation_hash="0" * 64,
            mutation_fingerprint={"lesson_id": "lesson-1"},
        )

    assert exc_info.value.detail["confirmation_status"] == "mismatch"


async def test_confirmed_mutation_appends_unbind_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())
    inserted: list[dict[str, Any]] = []
    plan = guard.SpecialOfferCourseDependencyPlan(
        affected_course_ids=(COURSE_ID,),
        mutation_kind="lesson_title_change",
        affected_offers=(
            {
                "special_offer_id": OFFER_ID,
                "current_binding_generation_id": GENERATION_ID,
            },
        ),
        confirmation_plan_hash="c" * 64,
        confirmed=True,
    )

    async def fake_insert_unbind_event(conn: Any, **kwargs):
        del conn
        inserted.append(kwargs)
        return {"id": "event-1"}

    monkeypatch.setattr(guard, "_insert_unbind_event", fake_insert_unbind_event)

    rows = await guard.append_course_dependency_invalidation_events(
        plan,
        actor_subject_id="00000000-0000-0000-0000-000000000901",
    )

    assert rows == [{"id": "event-1"}]
    assert inserted[0]["special_offer_id"] == OFFER_ID
    assert inserted[0]["generation_id"] == GENERATION_ID
    assert inserted[0]["plan"].mutation_kind == "lesson_title_change"


async def test_special_offer_input_dependency_requires_confirmation_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())

    async def fake_affected_offer_rows_for_special_offer(conn: Any, special_offer_id):
        del conn
        return [
            {
                "course_id": None,
                "special_offer_id": special_offer_id,
                "title": "Vit Magi",
                "lifecycle_status": "active",
                "sellable": True,
                "prepared": True,
            }
        ]

    async def fake_enrich(conn: Any, offer):
        del conn
        return {
            **offer,
            "current_package_description_input_hash": "a" * 64,
            "current_binding_generation_id": GENERATION_ID,
            "current_binding_input_hash": "b" * 64,
        }

    monkeypatch.setattr(
        guard,
        "_affected_offer_rows_for_special_offer",
        fake_affected_offer_rows_for_special_offer,
    )
    monkeypatch.setattr(
        guard,
        "_enrich_offer_with_package_description_state",
        fake_enrich,
    )

    with pytest.raises(guard.SpecialOfferCourseDependencyError) as exc_info:
        await guard.require_special_offer_dependency_confirmation(
            special_offer_id=OFFER_ID,
            mutation_kind="special_offer_execution_package_description_input_change",
            confirmation_hash=None,
            changed_input_surfaces=["selected_course_order", "product_title"],
            mutation_fingerprint={"course_ids": [COURSE_ID], "product_title": "Vit"},
        )

    detail = exc_info.value.detail
    assert detail["error_code"] == guard.ERROR_CODE
    assert detail["affected_offer_ids"] == [OFFER_ID]
    assert detail["affected_course_id"] is None
    assert detail["changed_input_surfaces"] == [
        "selected_course_order",
        "product_title",
    ]
    assert len(detail["confirmation_plan_hash"]) == 64


async def test_archived_offers_do_not_cause_dependency_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "pool", _FakePool())

    async def fake_affected_offer_rows(conn: Any, course_ids):
        del conn, course_ids
        return []

    monkeypatch.setattr(guard, "_affected_offer_rows", fake_affected_offer_rows)

    plan = await guard.require_course_dependency_confirmation(
        course_id=COURSE_ID,
        mutation_kind="course_title_change",
        confirmation_hash=None,
        mutation_fingerprint={"title": "Updated title"},
    )

    assert plan.confirmed is True
    assert plan.affected_offers == ()
    assert plan.requires_invalidation is False


def test_affected_offer_queries_exclude_archived_offers() -> None:
    assert "lifecycle_status, '')) <> 'archived'" in guard._PROTECTED_OFFER_PREDICATE_SQL
