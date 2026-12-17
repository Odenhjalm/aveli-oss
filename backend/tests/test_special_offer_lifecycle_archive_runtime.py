from __future__ import annotations

import hashlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from app.routes import special_offers as special_offer_routes
from app.routes.special_offers import SpecialOfferArchiveRequest
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferCreate, SpecialOfferRead
from app.services import (
    special_offer_checkout_service,
    special_offer_execution_service,
    special_offers_service,
)
from app.main import app

pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = UUID("00000000-0000-0000-0000-000000000111")
OTHER_TEACHER_ID = UUID("00000000-0000-0000-0000-000000000222")
COURSE_ID = UUID("00000000-0000-0000-0000-000000000333")
OFFER_ID = UUID("00000000-0000-0000-0000-000000000444")
STATE_HASH = "a" * 64


def _route_keys() -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in app.routes
        for method in sorted(
            (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}
        )
    }


def _row(
    *,
    teacher_id: UUID = TEACHER_ID,
    lifecycle_status: str = "active",
    sellable: bool = True,
) -> dict[str, object]:
    return {
        "id": OFFER_ID,
        "teacher_id": teacher_id,
        "price_amount_cents": 1900,
        "price_currency": "sek",
        "state_hash": STATE_HASH,
        "prepared_state_hash": STATE_HASH,
        "prepared_at": object(),
        "stripe_product_id": "prod_offer",
        "active_stripe_price_id": "price_offer",
        "sellable": sellable,
        "lifecycle_status": lifecycle_status,
        "offer_class": "teacher_authored",
        "created_at": object(),
        "updated_at": object(),
    }


def _offer(
    *,
    teacher_id: UUID = TEACHER_ID,
    lifecycle_status: str = "active",
    sellable: bool = False,
) -> SpecialOfferRead:
    return SpecialOfferRead(
        id=OFFER_ID,
        teacher_id=teacher_id,
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
        sellable=sellable,
        lifecycle_status=lifecycle_status,
        courses=[SpecialOfferCourse(course_id=COURSE_ID, position=1)],
    )


def _ready_state(**overrides: object) -> dict[str, object]:
    state: dict[str, object] = {
        "special_offer_id": str(OFFER_ID),
        "active_output_id": None,
        "active_media_asset_id": None,
        "state_hash": STATE_HASH,
        "attempt_id": None,
        "status": None,
        "text_id": None,
        "source_count": 1,
        "overwrite_applied": False,
        "image_current": False,
        "image_required": True,
        "sellable": False,
        "checkout_ready": False,
        "activation_ready": False,
        "activation_blocked_reason": "activation_requires_prepared",
        "prepared": False,
        "prepared_at": None,
        "price_currency": "sek",
        "formatted_price": "19 kr",
        "commerce_status": "inactive",
        "blocked_reason": "offer_not_active",
    }
    state.update(overrides)
    return state


async def test_archive_route_exists() -> None:
    assert (
        "POST",
        "/api/teachers/special-offers/{special_offer_id}/archive",
    ) in _route_keys()


async def test_activate_route_exists() -> None:
    assert (
        "POST",
        "/api/teachers/special-offers/{special_offer_id}/activate",
    ) in _route_keys()


async def test_archive_active_offer_writes_event_and_suppresses_sellable(
    monkeypatch,
) -> None:
    events: list[tuple[str, object]] = []

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_get_for_update(*args, **kwargs):
        return _row(lifecycle_status="active", sellable=True)

    async def fake_archive_current_state(*args, **kwargs):
        events.append(
            (
                "archive",
                kwargs["expected_previous_lifecycle_status"],
            )
        )
        return _row(lifecycle_status="archived", sellable=False)

    async def fake_insert_event(*args, **kwargs):
        events.append(("event", kwargs))
        return {"id": uuid4()}

    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="archived", sellable=False)

    monkeypatch.setattr(special_offers_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "get_special_offer_for_update",
        fake_get_for_update,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "update_special_offer_lifecycle_state",
        fake_archive_current_state,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "insert_special_offer_lifecycle_event",
        fake_insert_event,
    )
    monkeypatch.setattr(special_offers_service, "get_offer", fake_get_offer)

    archived = await special_offers_service.archive_offer(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        actor_subject_id=TEACHER_ID,
        reason_code="Teacher_Archive",
        request_id="archive-request-1",
    )

    assert archived.lifecycle_status == "archived"
    assert archived.sellable is False
    assert events[0] == ("archive", "active")
    assert events[1][0] == "event"
    event_payload = events[1][1]
    assert event_payload["previous_lifecycle_status"] == "active"
    assert event_payload["next_lifecycle_status"] == "archived"
    assert event_payload["actor_subject_id"] == str(TEACHER_ID)
    assert event_payload["reason_code"] == "teacher_archive"
    assert event_payload["request_id"] == "archive-request-1"


async def test_activate_prepared_offer_writes_event_after_backend_guards(
    monkeypatch,
) -> None:
    events: list[tuple[str, object]] = []

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_takeover(*args, **kwargs):
        return None

    monkeypatch.setattr(
        special_offer_execution_service,
        "_archive_superseded_family_offers",
        fake_takeover,
    )

    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="prepared", sellable=True)

    async def fake_get_for_update(*args, **kwargs):
        return _row(lifecycle_status="prepared", sellable=True)

    async def fake_get_readiness(*args, **kwargs):
        return {"special_offer_id": str(OFFER_ID)}

    async def fake_activation_blocker(*args, **kwargs):
        return None

    async def fake_update_lifecycle(*args, **kwargs):
        events.append(("activate", kwargs))
        return _row(lifecycle_status="active", sellable=True)

    async def fake_insert_event(*args, **kwargs):
        events.append(("event", kwargs))
        return {"id": uuid4()}

    async def fake_build_state(*args, **kwargs):
        return _ready_state(
            activation_ready=True,
            activation_blocked_reason=None,
            lifecycle_status="active",
            sellable=True,
        )

    monkeypatch.setattr(special_offer_execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(special_offer_execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "get_special_offer_for_update",
        fake_get_for_update,
    )
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "get_special_offer_readiness",
        fake_get_readiness,
    )
    monkeypatch.setattr(
        special_offer_execution_service,
        "_activation_blocked_reason",
        fake_activation_blocker,
    )
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "update_special_offer_lifecycle_state",
        fake_update_lifecycle,
    )
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "insert_special_offer_lifecycle_event",
        fake_insert_event,
    )
    monkeypatch.setattr(
        special_offer_execution_service,
        "_build_execution_state",
        fake_build_state,
    )

    activated = await special_offer_execution_service.activate_special_offer(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        actor_subject_id=TEACHER_ID,
        reason_code="Teacher_Activate",
        request_id="activate-request-1",
    )

    assert activated["lifecycle_status"] == "active"
    assert events[0][0] == "activate"
    assert events[0][1]["expected_previous_lifecycle_status"] == "prepared"
    assert events[0][1]["next_lifecycle_status"] == "active"
    assert events[0][1]["sellable"] is True
    event_payload = events[1][1]
    assert event_payload["previous_lifecycle_status"] == "prepared"
    assert event_payload["next_lifecycle_status"] == "active"
    assert event_payload["actor_subject_id"] == str(TEACHER_ID)
    assert event_payload["reason_code"] == "teacher_activate"
    assert event_payload["request_id"] == "activate-request-1"


async def test_activate_draft_offer_stops_before_readiness_side_effects(
    monkeypatch,
) -> None:
    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="draft")

    async def fake_get_for_update(*args, **kwargs):
        return _row(lifecycle_status="draft", sellable=False)

    async def fail_side_effect(*args, **kwargs):
        raise AssertionError("draft activation must stop before readiness writes")

    monkeypatch.setattr(special_offer_execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(special_offer_execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "get_special_offer_for_update",
        fake_get_for_update,
    )
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "get_special_offer_readiness",
        fail_side_effect,
    )
    monkeypatch.setattr(
        special_offer_execution_service.special_offers_repo,
        "update_special_offer_lifecycle_state",
        fail_side_effect,
    )

    with pytest.raises(special_offer_execution_service.SpecialOfferDomainError) as exc_info:
        await special_offer_execution_service.activate_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            actor_subject_id=TEACHER_ID,
        )

    assert exc_info.value.code == "activation_requires_prepared"


async def test_archive_prepared_offer_writes_prepared_to_archived_event(
    monkeypatch,
) -> None:
    events: list[str] = []

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_get_for_update(*args, **kwargs):
        return _row(lifecycle_status="prepared", sellable=True)

    async def fake_archive_current_state(*args, **kwargs):
        events.append(f"archive:{kwargs['expected_previous_lifecycle_status']}")
        return _row(lifecycle_status="archived", sellable=False)

    async def fake_insert_event(*args, **kwargs):
        events.append(
            f"event:{kwargs['previous_lifecycle_status']}->{kwargs['next_lifecycle_status']}"
        )
        return {"id": uuid4()}

    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="archived")

    monkeypatch.setattr(special_offers_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "get_special_offer_for_update",
        fake_get_for_update,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "update_special_offer_lifecycle_state",
        fake_archive_current_state,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "insert_special_offer_lifecycle_event",
        fake_insert_event,
    )
    monkeypatch.setattr(special_offers_service, "get_offer", fake_get_offer)

    await special_offers_service.archive_offer(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        actor_subject_id=TEACHER_ID,
    )

    assert events == ["archive:prepared", "event:prepared->archived"]


async def test_archive_already_archived_offer_is_idempotent_noop(monkeypatch) -> None:
    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_get_for_update(*args, **kwargs):
        return _row(lifecycle_status="archived", sellable=False)

    async def fail_side_effect(*args, **kwargs):
        raise AssertionError("archived -> archived must not write another event")

    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="archived")

    monkeypatch.setattr(special_offers_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "get_special_offer_for_update",
        fake_get_for_update,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "update_special_offer_lifecycle_state",
        fail_side_effect,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "insert_special_offer_lifecycle_event",
        fail_side_effect,
    )
    monkeypatch.setattr(special_offers_service, "get_offer", fake_get_offer)

    archived = await special_offers_service.archive_offer(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        actor_subject_id=TEACHER_ID,
    )

    assert archived.lifecycle_status == "archived"


async def test_archive_rejects_not_owned_offer_before_mutation(monkeypatch) -> None:
    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_get_for_update(*args, **kwargs):
        return _row(teacher_id=OTHER_TEACHER_ID)

    async def fail_side_effect(*args, **kwargs):
        raise AssertionError("not-owned archive must not mutate")

    monkeypatch.setattr(special_offers_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "get_special_offer_for_update",
        fake_get_for_update,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "update_special_offer_lifecycle_state",
        fail_side_effect,
    )
    monkeypatch.setattr(
        special_offers_service.special_offers_repo,
        "insert_special_offer_lifecycle_event",
        fail_side_effect,
    )

    with pytest.raises(special_offers_service.SpecialOfferDomainError) as exc_info:
        await special_offers_service.archive_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            actor_subject_id=TEACHER_ID,
        )

    assert exc_info.value.code == "offer_not_owned"
    assert exc_info.value.status_code == 403


async def test_archive_route_uses_teacher_actor_and_backend_payload(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_archive_offer(*args, **kwargs):
        captured.update(kwargs)
        return _offer(lifecycle_status="archived")

    async def fake_build_payload(*args, **kwargs):
        return _ready_state()

    monkeypatch.setattr(
        special_offer_routes.special_offers_service,
        "archive_offer",
        fake_archive_offer,
    )
    monkeypatch.setattr(
        special_offer_routes,
        "_build_special_offer_execution_payload",
        fake_build_payload,
    )

    response = await special_offer_routes.archive_special_offer(
        OFFER_ID,
        SimpleNamespace(headers={"Idempotency-Key": "archive-idem-1"}),
        {"id": str(TEACHER_ID)},
        SpecialOfferArchiveRequest(reason_code="teacher_archive"),
    )

    assert response["sellable"] is False
    assert response["checkout_ready"] is False
    assert captured["special_offer_id"] == str(OFFER_ID)
    assert captured["teacher_id"] == str(TEACHER_ID)
    assert captured["actor_subject_id"] == str(TEACHER_ID)
    assert captured["reason_code"] == "teacher_archive"
    assert captured["request_id"] == "archive-idem-1"


async def test_activate_route_uses_teacher_actor_and_backend_payload(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_activate_offer(*args, **kwargs):
        captured.update(kwargs)
        return _ready_state(
            activation_ready=True,
            activation_blocked_reason=None,
            lifecycle_status="active",
        )

    async def fake_build_payload(*args, **kwargs):
        return _ready_state(
            activation_ready=True,
            activation_blocked_reason=None,
            lifecycle_status="active",
        )

    monkeypatch.setattr(
        special_offer_routes.special_offer_execution_service,
        "activate_special_offer",
        fake_activate_offer,
    )
    monkeypatch.setattr(
        special_offer_routes,
        "_build_special_offer_execution_payload",
        fake_build_payload,
    )

    response = await special_offer_routes.activate_special_offer(
        OFFER_ID,
        SimpleNamespace(headers={"Idempotency-Key": "activate-idem-1"}),
        {"id": str(TEACHER_ID)},
        special_offer_routes.SpecialOfferActivateRequest(
            reason_code="teacher_activate"
        ),
    )

    assert response["lifecycle_status"] == "active"
    assert captured["special_offer_id"] == str(OFFER_ID)
    assert captured["teacher_id"] == str(TEACHER_ID)
    assert captured["actor_subject_id"] == str(TEACHER_ID)
    assert captured["reason_code"] == "teacher_activate"
    assert captured["request_id"] == "activate-idem-1"


async def test_current_read_excludes_archived_and_replacement_create_is_allowed(
    monkeypatch,
) -> None:
    async def fake_current_special_offer_id_for_teacher(teacher_id: str):
        assert teacher_id == str(TEACHER_ID)
        return None

    async def fake_create_execution(*args, **kwargs):
        return _ready_state(special_offer_id=str(uuid4()))

    async def fake_build_payload(*args, **kwargs):
        return _ready_state(special_offer_id=kwargs["special_offer_id"])

    monkeypatch.setattr(
        special_offer_routes,
        "_current_special_offer_id_for_teacher",
        fake_current_special_offer_id_for_teacher,
    )
    monkeypatch.setattr(
        special_offer_routes.special_offer_execution_service,
        "create_special_offer_execution",
        fake_create_execution,
    )
    monkeypatch.setattr(
        special_offer_routes,
        "_build_special_offer_execution_payload",
        fake_build_payload,
    )

    payload = SpecialOfferCreate(
        course_ids=[COURSE_ID],
        price_amount_cents=1900,
        price_currency="sek",
    )
    response = await special_offer_routes.create_special_offer_execution(
        payload,
        {"id": str(TEACHER_ID)},
    )

    assert response["sellable"] is False
    source = Path("backend/app/repositories/special_offers.py").read_text(
        encoding="utf-8"
    )
    assert "AND so.lifecycle_status <> 'archived'" in source


async def test_current_read_logs_empty_with_hashed_teacher_subject(
    monkeypatch,
    caplog,
) -> None:
    async def fake_current_special_offer_id_for_teacher(teacher_id: str):
        assert teacher_id == str(TEACHER_ID)
        return None

    monkeypatch.setattr(
        special_offer_routes,
        "_current_special_offer_id_for_teacher",
        fake_current_special_offer_id_for_teacher,
    )
    caplog.set_level(logging.WARNING, logger=special_offer_routes.logger.name)

    with pytest.raises(HTTPException) as exc_info:
        await special_offer_routes.get_current_special_offer_execution_state(
            {"id": str(TEACHER_ID)}
        )

    assert exc_info.value.status_code == 404
    records = [
        record
        for record in caplog.records
        if record.getMessage() == "special_offer_execution_current_empty"
    ]
    assert len(records) == 1
    record = records[0]
    expected_hash = hashlib.sha256(str(TEACHER_ID).encode("utf-8")).hexdigest()[:16]
    assert record.teacher_subject_hash == expected_hash
    assert record.matched_offer_count == 0
    assert record.reason == "no_non_archived_special_offer_for_resolved_teacher"
    assert str(TEACHER_ID) not in caplog.text


async def test_archived_offer_update_generate_regenerate_and_prepare_are_blocked(
    monkeypatch,
) -> None:
    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="archived")

    async def fake_owned(*args, **kwargs):
        return None

    async def fail_side_effect(*args, **kwargs):
        raise AssertionError("archived offer must stop before side effects")

    monkeypatch.setattr(special_offer_execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        special_offer_execution_service,
        "_ensure_owned_offer",
        fake_owned,
    )
    monkeypatch.setattr(
        special_offer_execution_service,
        "_get_active_output",
        fail_side_effect,
    )
    monkeypatch.setattr(
        special_offer_execution_service,
        "_load_canonical_source_bytes",
        fail_side_effect,
    )
    monkeypatch.setattr(
        special_offer_execution_service,
        "_ensure_current_prepare_image",
        fail_side_effect,
    )
    monkeypatch.setattr(
        special_offer_execution_service,
        "_resolve_prepare_stripe_mapping",
        fail_side_effect,
    )

    with pytest.raises(special_offer_execution_service.SpecialOfferDomainError) as update_exc:
        await special_offer_execution_service.update_special_offer_execution(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            price_amount_cents=2900,
        )
    assert update_exc.value.code == "offer_not_active"

    with pytest.raises(special_offer_execution_service.SpecialOfferDomainError) as generate_exc:
        await special_offer_execution_service.generate_special_offer_image(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )
    assert generate_exc.value.code == "offer_not_active"

    with pytest.raises(special_offer_execution_service.SpecialOfferDomainError) as regenerate_exc:
        await special_offer_execution_service.regenerate_special_offer_image(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            confirm_overwrite=True,
        )
    assert regenerate_exc.value.code == "offer_not_active"

    with pytest.raises(special_offer_execution_service.SpecialOfferDomainError) as prepare_exc:
        await special_offer_execution_service.prepare_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )
    assert prepare_exc.value.code == "offer_not_active"


async def test_checkout_refuses_archived_offer(monkeypatch) -> None:
    async def fake_load(*args, **kwargs):
        return _offer(lifecycle_status="archived"), {"lifecycle_status": "archived"}, []

    monkeypatch.setattr(
        special_offer_checkout_service,
        "_load_checkout_authority",
        fake_load,
    )

    with pytest.raises(
        special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc_info:
        await special_offer_checkout_service.create_checkout_session(
            object(),
            special_offer_id=OFFER_ID,
            user={"id": uuid4()},
        )

    assert exc_info.value.error_code == special_offer_checkout_service.OFFER_NOT_ACTIVE
    assert exc_info.value.status_code == 409


def test_archive_runtime_preserves_no_delete_and_no_commerce_boundaries() -> None:
    repo_source = Path("backend/app/repositories/special_offers.py").read_text(
        encoding="utf-8"
    )
    service_source = Path("backend/app/services/special_offers_service.py").read_text(
        encoding="utf-8"
    )
    slot_0048 = Path(
        "backend/supabase/baseline_v2_slots/"
        "V2_0048_special_offer_phase4b_prepare_sellability.sql"
    ).read_text(encoding="utf-8")
    slot_0050 = Path(
        "backend/supabase/baseline_v2_slots/"
        "V2_0050_special_offer_lifecycle_events.sql"
    ).read_text(encoding="utf-8")

    assert "INSERT INTO app.special_offer_lifecycle_events" in repo_source
    assert "update_special_offer_lifecycle_state" in repo_source
    assert "next_lifecycle_status=\"archived\"" in service_source
    assert "sellable = %s" in repo_source
    assert "DELETE FROM app.special_offers" not in repo_source
    assert "DELETE FROM app.special_offers" not in service_source
    assert "special_offers_no_destructive_delete" in slot_0048
    assert "special_offer_lifecycle_events_append_only" in slot_0050

    forbidden = (
        "stripe.checkout.Session.create",
        "create_order",
        "mark_order_paid",
        "record_payment",
        "create_course_enrollment",
        "fulfill_bundle_order_snapshot",
        "mixed_feed",
        "discovery",
    )
    for token in forbidden:
        assert token not in service_source
