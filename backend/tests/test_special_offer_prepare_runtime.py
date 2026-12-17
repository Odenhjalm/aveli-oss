from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from app import stripe_mode

from app.routes import special_offers as special_offer_routes
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import (
    special_offer_checkout_service,
    special_offer_execution_service as service,
)

pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = UUID("00000000-0000-0000-0000-000000000111")
OTHER_TEACHER_ID = UUID("00000000-0000-0000-0000-000000000222")
COURSE_ID = UUID("00000000-0000-0000-0000-000000000333")
OFFER_ID = UUID("00000000-0000-0000-0000-000000000444")
STATE_HASH = "a" * 64


def _offer(
    *,
    teacher_id: UUID = TEACHER_ID,
    price_amount_cents: int = 1900,
    price_currency: str = "sek",
    state_hash: str = STATE_HASH,
    lifecycle_status: str = "active",
    stripe_product_id: str | None = None,
    active_stripe_price_id: str | None = None,
    product_title: str | None = "Premiumerbjudande",
    product_description: str | None = "Backendstyrt erbjudande.",
    product_tagline: str | None = "Aveli",
) -> SpecialOfferRead:
    return SpecialOfferRead(
        id=OFFER_ID,
        teacher_id=teacher_id,
        price_amount_cents=price_amount_cents,
        price_currency=price_currency,
        product_title=product_title,
        product_description=product_description,
        product_tagline=product_tagline,
        state_hash=state_hash,
        stripe_product_id=stripe_product_id,
        active_stripe_price_id=active_stripe_price_id,
        lifecycle_status=lifecycle_status,
        courses=[SpecialOfferCourse(course_id=COURSE_ID, position=1)],
    )


def _ready_state(**overrides):
    state = {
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
        "prepared": False,
        "prepared_at": None,
        "price_currency": "sek",
        "formatted_price": "19 kr",
        "commerce_status": "prepare_required",
        "blocked_reason": "prepare_required",
    }
    state.update(overrides)
    return state


@pytest.fixture(autouse=True)
def _canonical_prepare_inputs(monkeypatch):
    async def usable_package_description(*args, **kwargs):
        return SimpleNamespace(usable=True, failure_reason=None)

    async def commerce_not_current(*args, **kwargs):
        return {"commerce_mapping_current": False}

    monkeypatch.setattr(
        service.special_offer_usable_package_description_service,
        "resolve_usable_special_offer_package_description",
        usable_package_description,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_readiness",
        commerce_not_current,
    )


async def test_create_execution_persists_state_without_image_or_stripe(monkeypatch):
    events: list[tuple[str, object]] = []

    async def fake_create_offer_state(*args, **kwargs):
        events.append(("persist", kwargs["price_currency"]))
        return SimpleNamespace(id=OFFER_ID, teacher_id=TEACHER_ID)

    async def fake_get_state(*args, **kwargs):
        events.append(("read", kwargs["special_offer_id"]))
        return _ready_state()

    async def fail_generate(*args, **kwargs):
        raise AssertionError("create/update must not generate images")

    async def fail_stripe(*args, **kwargs):
        raise AssertionError("create/update must not sync Stripe")

    monkeypatch.setattr(service, "_create_offer_state", fake_create_offer_state)
    monkeypatch.setattr(service, "get_special_offer_execution_state", fake_get_state)
    monkeypatch.setattr(service, "generate_special_offer_image", fail_generate)
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", fail_stripe)

    state = await service.create_special_offer_execution(
        object(),
        teacher_id=TEACHER_ID,
        course_ids=[COURSE_ID],
        price_amount_cents=1900,
        price_currency="sek",
    )

    assert events == [("persist", "sek"), ("read", OFFER_ID)]
    assert state["sellable"] is False
    assert state["checkout_ready"] is False


async def test_update_execution_persists_changes_without_image_or_stripe(monkeypatch):
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer()

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_require_owned(*args, **kwargs):
        events.append("owned")

    async def fake_validate_courses(*args, **kwargs):
        events.append("courses")

    async def fake_update_price(*args, **kwargs):
        events.append(
            f"price:{kwargs['price_amount_cents']}:{kwargs['price_currency']}"
        )

    async def fake_replace_courses(*args, **kwargs):
        events.append("replace_courses")

    async def fake_get_state(*args, **kwargs):
        return _ready_state(state_hash="b" * 64)

    async def fake_require_dependency(*args, **kwargs):
        events.append("dependency")
        return None

    async def fake_append_dependency(*args, **kwargs):
        events.append("dependency_unbind")
        return []

    async def fail_image(*args, **kwargs):
        raise AssertionError("update must not prepare images")

    async def fail_stripe(*args, **kwargs):
        raise AssertionError("update must not prepare Stripe")

    async def fake_canonical_course_ids(db, course_ids):
        return [str(course_id) for course_id in course_ids]

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_canonical_course_ids", fake_canonical_course_ids)
    monkeypatch.setattr(service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(service, "_require_owned_special_offer", fake_require_owned)
    monkeypatch.setattr(service, "_validate_selected_courses", fake_validate_courses)
    monkeypatch.setattr(
        service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )
    monkeypatch.setattr(
        service.special_offer_course_dependency_guard,
        "append_course_dependency_invalidation_events_to_connection",
        fake_append_dependency,
    )
    monkeypatch.setattr(
        service.special_offers_repo, "update_special_offer_price", fake_update_price
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "replace_special_offer_courses",
        fake_replace_courses,
    )
    monkeypatch.setattr(service, "get_special_offer_execution_state", fake_get_state)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fail_image)
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", fail_stripe)

    updated = await service.update_special_offer_execution(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        course_ids=[COURSE_ID, uuid4()],
        price_amount_cents=2900,
        price_currency="eur",
    )

    assert events == [
        "dependency",
        "owned",
        "courses",
        "price:2900:eur",
        "replace_courses",
        "dependency_unbind",
    ]
    assert updated["sellable"] is False
    assert updated["checkout_ready"] is False


async def test_prepare_validates_ownership_and_lifecycle_before_side_effects(
    monkeypatch,
):
    async def fake_get_offer_other_owner(*args, **kwargs):
        return _offer(teacher_id=OTHER_TEACHER_ID)

    async def fail_side_effect(*args, **kwargs):
        raise AssertionError("prepare must stop before side effects")

    monkeypatch.setattr(service, "get_offer", fake_get_offer_other_owner)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fail_side_effect)
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", fail_side_effect)

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service.prepare_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.code == "offer_not_owned"

    async def fake_get_offer_stopped(*args, **kwargs):
        return _offer(lifecycle_status="archived")

    monkeypatch.setattr(service, "get_offer", fake_get_offer_stopped)

    with pytest.raises(service.SpecialOfferDomainError) as stopped_exc:
        await service.prepare_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )

    assert stopped_exc.value.code == "offer_not_active"


async def test_prepare_generates_image_syncs_stripe_writes_ledger_and_projects_readiness(
    monkeypatch,
):
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer()

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_validate_courses(*args, **kwargs):
        events.append("validate_courses")

    async def fake_hybrid_image(*args, **kwargs):
        events.append("hybrid_image")
        return {"attempt_id": uuid4(), "source_count": 1, "status": "succeeded"}

    async def fake_stripe(*args, **kwargs):
        events.append("stripe")
        return "prod_offer", "price_offer"

    async def fake_insert_mapping(*args, **kwargs):
        events.append(
            f"ledger:{kwargs['stripe_product_id']}:{kwargs['stripe_price_id']}"
        )

    async def fake_mark_prepared(*args, **kwargs):
        events.append(f"prepared:{kwargs['commerce_terms_hash']}")

    async def fake_build_state(*args, **kwargs):
        return _ready_state(
            sellable=True,
            checkout_ready=True,
            prepared=True,
            image_current=True,
            image_required=False,
            commerce_status="checkout_ready",
            blocked_reason=None,
        )

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(service, "_validate_selected_courses", fake_validate_courses)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fake_hybrid_image)
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", fake_stripe)
    monkeypatch.setattr(
        service.special_offers_repo,
        "insert_special_offer_stripe_price_mapping",
        fake_insert_mapping,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "mark_special_offer_prepared",
        fake_mark_prepared,
    )
    monkeypatch.setattr(service, "_build_execution_state", fake_build_state)

    result = await service.prepare_special_offer(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
    )

    assert events == [
        "validate_courses",
        "hybrid_image",
        "stripe",
        "ledger:prod_offer:price_offer",
        "prepared:578405f1bea9a9651bc76b65afeb37e60a738663c14360ac4dc71b8b0c1c01bc",
    ]
    assert result["sellable"] is True
    assert result["checkout_ready"] is True
    assert "stripe_product_id" not in result
    assert "active_stripe_price_id" not in result


async def test_prepare_reconciles_equivalent_legacy_commerce_evidence_idempotently(
    monkeypatch,
):
    events: list[str] = []
    offer = _offer(
        stripe_product_id="prod_legacy",
        active_stripe_price_id="price_legacy",
    )

    async def fake_get_offer(*args, **kwargs):
        return offer

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_validate_courses(*args, **kwargs):
        return None

    async def fake_current_image(*args, **kwargs):
        return None

    async def fake_readiness(*args, **kwargs):
        return {
            "commerce_mapping_current": False,
            "stripe_product_id": "prod_legacy",
            "active_stripe_price_id": "price_legacy",
        }

    async def fake_legacy_mapping(*args, **kwargs):
        return {
            "special_offer_id": str(OFFER_ID),
            "stripe_product_id": "prod_legacy",
            "stripe_price_id": "price_legacy",
            "price_amount_cents": 1900,
            "price_currency": "sek",
            "state_hash": STATE_HASH,
            "commerce_terms_hash": None,
        }

    async def fake_reconcile(*args, **kwargs):
        events.append(f"reconcile:{kwargs['commerce_terms_hash']}")
        return {"commerce_terms_hash": kwargs["commerce_terms_hash"]}

    async def fail_provider_or_insert(*args, **kwargs):
        raise AssertionError("proven legacy evidence must not call Stripe or insert")

    async def fake_mark_prepared(*args, **kwargs):
        events.append(f"prepared:{kwargs['commerce_terms_hash']}")

    async def fake_build_state(*args, **kwargs):
        return _ready_state(checkout_ready=True)

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(service, "_validate_selected_courses", fake_validate_courses)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fake_current_image)
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_readiness",
        fake_readiness,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_active_special_offer_stripe_price_mapping",
        fake_legacy_mapping,
        raising=False,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "reconcile_legacy_special_offer_stripe_price_mapping",
        fake_reconcile,
        raising=False,
    )
    monkeypatch.setattr(
        service, "_resolve_prepare_stripe_mapping", fail_provider_or_insert
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "insert_special_offer_stripe_price_mapping",
        fail_provider_or_insert,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "mark_special_offer_prepared",
        fake_mark_prepared,
    )
    monkeypatch.setattr(service, "_build_execution_state", fake_build_state)

    for _ in range(2):
        await service.prepare_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )

    expected_hash = "578405f1bea9a9651bc76b65afeb37e60a738663c14360ac4dc71b8b0c1c01bc"
    assert events == [
        f"reconcile:{expected_hash}",
        f"prepared:{expected_hash}",
        f"reconcile:{expected_hash}",
        f"prepared:{expected_hash}",
    ]


async def test_prepare_final_cas_failure_rolls_back_partial_commerce_evidence(
    monkeypatch,
):
    events: list[str] = []
    partial_commerce_evidence = False

    class FakeConnection:
        cursor = object()

        async def commit(self) -> None:
            events.append("commit")

        async def rollback(self) -> None:
            nonlocal partial_commerce_evidence
            partial_commerce_evidence = False
            events.append("rollback")

    offer = _offer(
        stripe_product_id="prod_legacy",
        active_stripe_price_id="price_legacy",
    )

    async def fake_get_offer(*args, **kwargs):
        return offer

    async def fake_noop(*args, **kwargs):
        return None

    async def fake_readiness(*args, **kwargs):
        return {"commerce_mapping_current": False}

    async def fake_legacy_mapping(*args, **kwargs):
        return {
            "special_offer_id": str(OFFER_ID),
            "stripe_product_id": "prod_legacy",
            "stripe_price_id": "price_legacy",
            "price_amount_cents": 1900,
            "price_currency": "sek",
            "state_hash": STATE_HASH,
            "commerce_terms_hash": None,
        }

    async def fake_reconcile(*args, **kwargs):
        nonlocal partial_commerce_evidence
        partial_commerce_evidence = True
        events.append("reconcile")
        return {"commerce_terms_hash": kwargs["commerce_terms_hash"]}

    async def fail_final_cas(*args, **kwargs):
        events.append("final-cas")
        raise LookupError("prepare CAS lost")

    async def fail_provider(*args, **kwargs):
        raise AssertionError("proven legacy evidence must not call Stripe")

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_validate_selected_courses", fake_noop)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fake_noop)
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_readiness",
        fake_readiness,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_active_special_offer_stripe_price_mapping",
        fake_legacy_mapping,
        raising=False,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "reconcile_legacy_special_offer_stripe_price_mapping",
        fake_reconcile,
        raising=False,
    )
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", fail_provider)
    monkeypatch.setattr(
        service.special_offers_repo,
        "mark_special_offer_prepared",
        fail_final_cas,
    )

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service.prepare_special_offer(
            FakeConnection(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.code == "prepare_failed"
    assert events == ["reconcile", "final-cas", "rollback"]
    assert partial_commerce_evidence is False


def test_legacy_commerce_reconciliation_rejects_different_broad_state() -> None:
    mapping = {
        "special_offer_id": str(OFFER_ID),
        "stripe_product_id": "prod_legacy",
        "stripe_price_id": "price_legacy",
        "price_amount_cents": 1900,
        "price_currency": "sek",
        "state_hash": "b" * 64,
        "commerce_terms_hash": None,
    }
    offer = _offer(
        stripe_product_id="prod_legacy",
        active_stripe_price_id="price_legacy",
    )

    assert not service._legacy_commerce_mapping_proves_equivalence(
        mapping,
        offer=offer,
        commerce_terms_hash="c" * 64,
    )


async def test_prepare_image_failure_does_not_mark_sellable(monkeypatch):
    async def fake_get_offer(*args, **kwargs):
        return _offer()

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    async def fake_validate_courses(*args, **kwargs):
        return None

    async def fail_image(*args, **kwargs):
        raise service.SpecialOfferDomainError("image_prepare_failed", status_code=503)

    async def fail_stripe(*args, **kwargs):
        raise AssertionError("Stripe must not run after image failure")

    async def fail_mark(*args, **kwargs):
        raise AssertionError("sellable must not be marked after image failure")

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(service, "_validate_selected_courses", fake_validate_courses)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fail_image)
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", fail_stripe)
    monkeypatch.setattr(
        service.special_offers_repo, "mark_special_offer_prepared", fail_mark
    )

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service.prepare_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.code == "image_prepare_failed"


async def test_prepare_image_failure_logs_internal_stage_without_changing_error(
    monkeypatch,
    caplog,
):
    async def fake_active_output(*args, **kwargs):
        return None

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    async def usable_image(*args, **kwargs):
        return SimpleNamespace(usable=True, failure_reason=None)

    async def fail_hybrid(*args, **kwargs):
        try:
            raise RuntimeError("hybrid campaign renderer unavailable")
        except RuntimeError as exc:
            raise service.SpecialOfferDomainError(
                "campaign_composition_failed",
                status_code=503,
                context={"stage": "hybrid_image_composition_started"},
            ) from exc

    async def fail_source_bytes(*args, **kwargs):
        raise AssertionError("prepare must not load deterministic legacy sources")

    async def fail_composite(*args, **kwargs):
        raise AssertionError("prepare must not route through legacy compositor")

    monkeypatch.setattr(service, "_get_active_output", fake_active_output)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(
        service.special_offer_usable_image_service,
        "resolve_usable_special_offer_image",
        usable_image,
    )
    monkeypatch.setattr(
        service,
        "_rebuild_special_offer_composite_from_selected_image",
        fail_hybrid,
    )
    monkeypatch.setattr(service, "_load_canonical_source_bytes", fail_source_bytes)
    monkeypatch.setattr(service, "_create_special_offer_composite", fail_composite)

    caplog.set_level("ERROR", logger=service.logger.name)
    service.logger.addHandler(caplog.handler)
    monkeypatch.setattr(service.logger, "propagate", False)
    try:
        with pytest.raises(service.SpecialOfferDomainError) as exc_info:
            await service._ensure_current_prepare_image(
                object(),
                special_offer_id=str(OFFER_ID),
                offer=_offer(),
            )
    finally:
        service.logger.removeHandler(caplog.handler)

    assert exc_info.value.code == "image_prepare_failed"
    assert exc_info.value.status_code == 503
    assert exc_info.value.context["stage"] == "hybrid_image_composition_started"
    assert (
        exc_info.value.context["upstream_error_code"] == "campaign_composition_failed"
    )

    failure_records = [
        record
        for record in caplog.records
        if record.getMessage().startswith("special_offer_prepare_failed")
    ]
    assert failure_records
    record = failure_records[-1]
    assert record.special_offer_id == str(OFFER_ID)
    assert record.stage == "hybrid_image_composition_started"
    assert record.error_code == "campaign_composition_failed"
    assert record.status_code == 503
    assert record.exception_type == "RuntimeError"
    assert record.exception_message == "hybrid campaign renderer unavailable"
    assert record.exc_info is not None


async def test_prepare_teacher_upload_does_not_call_generator(monkeypatch):
    events: list[str] = []

    async def no_output(*args, **kwargs):
        return None

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    async def usable_teacher_image(*args, **kwargs):
        return SimpleNamespace(
            usable=True,
            source_kind="teacher_upload",
            failure_reason=None,
        )

    async def local_composite(*args, **kwargs):
        events.append("local_composite")
        return {"status": "succeeded", "source_count": 1}

    async def generator(*args, **kwargs):
        raise AssertionError("prepare must not call an AI image generator")

    monkeypatch.setattr(service, "_get_active_output", no_output)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(
        service.special_offer_usable_image_service,
        "resolve_usable_special_offer_image",
        usable_teacher_image,
        raising=False,
    )
    monkeypatch.setattr(
        service,
        "_rebuild_special_offer_composite_from_selected_image",
        local_composite,
        raising=False,
    )
    monkeypatch.setattr(service, "_try_create_explicit_hybrid_offer_image", generator)

    result = await service._ensure_current_prepare_image(
        object(),
        special_offer_id=str(OFFER_ID),
        offer=_offer(),
    )

    assert result["status"] == "succeeded"
    assert events == ["local_composite"]


async def test_prepare_with_current_content_and_commerce_skips_external_work(
    monkeypatch,
):
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer(
            stripe_product_id="prod_current",
            active_stripe_price_id="price_current",
        )

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def validate(*args, **kwargs):
        return None

    async def current_image(*args, **kwargs):
        return None

    async def current_readiness(*args, **kwargs):
        return {
            "commerce_mapping_current": True,
            "stripe_product_id": "prod_current",
            "active_stripe_price_id": "price_current",
        }

    async def external_work(*args, **kwargs):
        raise AssertionError("current prepare must not call Stripe or AI")

    async def ledger(*args, **kwargs):
        events.append("ledger")

    async def prepared(*args, **kwargs):
        events.append("prepared")

    async def state(*args, **kwargs):
        return _ready_state(checkout_ready=True)

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(service, "_validate_selected_courses", validate)
    monkeypatch.setattr(service, "_ensure_current_prepare_image", current_image)
    monkeypatch.setattr(service, "_resolve_prepare_stripe_mapping", external_work)
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_readiness",
        current_readiness,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "insert_special_offer_stripe_price_mapping",
        ledger,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "mark_special_offer_prepared",
        prepared,
    )
    monkeypatch.setattr(service, "_build_execution_state", state)

    await service.prepare_special_offer(
        object(), special_offer_id=OFFER_ID, teacher_id=TEACHER_ID
    )

    assert events == ["ledger", "prepared"]


async def test_prepare_reports_actual_missing_package_description(monkeypatch):
    async def fake_get_offer(*args, **kwargs):
        return _offer()

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    async def validate(*args, **kwargs):
        return None

    async def missing_text(*args, **kwargs):
        return SimpleNamespace(
            usable=False,
            failure_reason="special_offer_package_description_missing",
        )

    async def fail_image(*args, **kwargs):
        raise AssertionError("missing text must stop before image preparation")

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(service, "_validate_selected_courses", validate)
    monkeypatch.setattr(
        service.special_offer_usable_package_description_service,
        "resolve_usable_special_offer_package_description",
        missing_text,
    )
    monkeypatch.setattr(service, "_ensure_current_prepare_image", fail_image)

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service.prepare_special_offer(
            object(), special_offer_id=OFFER_ID, teacher_id=TEACHER_ID
        )

    assert exc_info.value.code == (
        "special_offer_package_description_missing_or_invalid"
    )
    assert exc_info.value.context["reason"] == (
        "special_offer_package_description_missing"
    )


async def test_prepare_reports_actual_missing_selected_image(monkeypatch):
    async def no_output(*args, **kwargs):
        return None

    @asynccontextmanager
    async def fake_connection_scope(*args, **kwargs):
        yield object()

    async def missing_image(*args, **kwargs):
        return SimpleNamespace(
            usable=False,
            failure_reason="special_offer_image_missing",
        )

    monkeypatch.setattr(service, "_get_active_output", no_output)
    monkeypatch.setattr(service, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(
        service.special_offer_usable_image_service,
        "resolve_usable_special_offer_image",
        missing_image,
    )

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service._ensure_current_prepare_image(
            object(), special_offer_id=str(OFFER_ID), offer=_offer()
        )

    assert exc_info.value.code == "image_prepare_failed"
    assert exc_info.value.context["upstream_error_code"] == (
        "special_offer_image_missing_or_invalid"
    )


async def test_prepare_stripe_sync_reuses_existing_product_and_matching_price(
    monkeypatch,
):
    calls = {"product_create": 0, "price_create": 0}

    monkeypatch.setattr(
        service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test", mode=stripe_mode.StripeMode.test,
        ),
    )

    def fake_product_retrieve(product_id: str, *, api_key):
        assert api_key == "sk_test_value"
        assert product_id == "prod_existing"
        return {
            "id": "prod_existing",
            "active": True,
            "metadata": {
                "type": "special_offer",
                "special_offer_id": str(OFFER_ID),
                "teacher_id": str(TEACHER_ID),
            },
        }

    def fake_price_retrieve(price_id: str, *, api_key):
        assert api_key == "sk_test_value"
        assert price_id == "price_existing"
        return {
            "id": "price_existing",
            "product": "prod_existing",
            "unit_amount": 1900,
            "currency": "sek",
            "active": True,
        }

    def fail_product_create(*args, **kwargs):
        calls["product_create"] += 1
        raise AssertionError("matching mapping must not create a product")

    def fail_price_create(*args, **kwargs):
        calls["price_create"] += 1
        raise AssertionError("matching mapping must not create a price")

    monkeypatch.setattr('app.stripe_client_facade.Product.retrieve', fake_product_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Product.create', fail_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fail_price_create)

    product_id, price_id = await service._resolve_prepare_stripe_mapping(
        _offer(
            stripe_product_id="prod_existing",
            active_stripe_price_id="price_existing",
        ),
        teacher_id=str(TEACHER_ID),
        commerce_terms_hash="c" * 64,
    )

    assert (product_id, price_id) == ("prod_existing", "price_existing")
    assert calls == {"product_create": 0, "price_create": 0}


async def test_prepare_stripe_sync_creates_new_price_when_amount_or_currency_differs(
    monkeypatch,
):
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test", mode=stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.Product.retrieve',
        lambda product_id, *, api_key: {
            "id": product_id,
            "active": True,
            "metadata": {
                "type": "special_offer",
                "special_offer_id": str(OFFER_ID),
                "teacher_id": str(TEACHER_ID),
            },
        },
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.Price.retrieve',
        lambda price_id, *, api_key: {
            "id": price_id,
            "product": "prod_existing",
            "unit_amount": 1900,
            "currency": "sek",
            "active": True,
        },
    )

    def fake_price_create(**kwargs):
        captured.update(kwargs)
        return {"id": "price_new"}

    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)

    product_id, price_id = await service._resolve_prepare_stripe_mapping(
        _offer(
            price_amount_cents=2900,
            price_currency="eur",
            stripe_product_id="prod_existing",
            active_stripe_price_id="price_old",
        ),
        teacher_id=str(TEACHER_ID),
        commerce_terms_hash="c" * 64,
    )

    assert (product_id, price_id) == ("prod_existing", "price_new")
    assert captured["product"] == "prod_existing"
    assert captured["unit_amount"] == 2900
    assert captured["currency"] == "eur"
    assert captured["metadata"]["type"] == "special_offer"
    assert captured["metadata"]["state_hash"] == STATE_HASH


async def test_prepare_stripe_sync_creates_product_with_special_offer_metadata(
    monkeypatch,
):
    captured_product: dict[str, object] = {}

    monkeypatch.setattr(
        service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test", mode=stripe_mode.StripeMode.test,
        ),
    )

    def fake_product_create(**kwargs):
        captured_product.update(kwargs)
        return {"id": "prod_new"}

    def fake_price_create(**kwargs):
        return {"id": "price_new"}

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fake_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)

    product_id, price_id = await service._resolve_prepare_stripe_mapping(
        _offer(),
        teacher_id=str(TEACHER_ID),
        commerce_terms_hash="c" * 64,
    )

    assert (product_id, price_id) == ("prod_new", "price_new")
    assert captured_product["metadata"] == {
        "type": "special_offer",
        "special_offer_id": str(OFFER_ID),
        "teacher_id": str(TEACHER_ID),
    }


async def test_route_payload_does_not_expose_stripe_identifiers(monkeypatch):
    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def fake_current_package_description(*args, **kwargs):
        return None

    monkeypatch.setattr(
        special_offer_routes.special_offers_service,
        "get_offer",
        fake_get_offer,
    )
    monkeypatch.setattr(
        special_offer_routes.special_offer_package_description_service,
        "read_current_package_description_projection",
        fake_current_package_description,
    )

    payload = await special_offer_routes._build_special_offer_execution_payload(
        special_offer_id=str(OFFER_ID),
        execution_state=_ready_state(
            sellable=True,
            checkout_ready=True,
            prepared=True,
            image_current=True,
            image_required=False,
            stripe_product_id="prod_hidden",
            active_stripe_price_id="price_hidden",
        ),
    )

    assert payload["sellable"] is True
    assert payload["lifecycle_status"] == "active"
    assert payload["checkout_ready"] is True
    assert payload["formatted_price"] == "19 kr"
    assert "stripe_product_id" not in payload
    assert "active_stripe_price_id" not in payload


async def test_checkout_service_refuses_not_active_offer_after_prepare_readiness(
    monkeypatch,
):
    async def fake_load(*args, **kwargs):
        return (
            _offer(
                lifecycle_status="prepared",
                stripe_product_id="prod_ready",
                active_stripe_price_id="price_ready",
            ),
            {"lifecycle_status": "prepared"},
            [],
        )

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


def test_prepare_runtime_has_no_checkout_order_or_entitlement_side_effects():
    source = Path("backend/app/services/special_offer_execution_service.py").read_text(
        encoding="utf-8"
    )
    forbidden = (
        "stripe.checkout.Session.create",
        "create_order",
        "mark_order_paid",
        "record_payment",
        "create_course_enrollment",
        "fulfill_bundle_order_snapshot",
        "orders.special_offer_id",
        "order_type = special_offer",
    )

    for token in forbidden:
        assert token not in source

    prepare_source = (
        inspect.getsource(service.prepare_special_offer)
        + inspect.getsource(service._prepare_loaded_special_offer)
    )
    assert "mark_special_offer_prepared" in prepare_source
    assert "_resolve_prepare_stripe_mapping" in prepare_source
    assert "checkout" not in prepare_source.lower()




async def test_operator_platform_prepare_refuses_a_teacher_offer_before_side_effects(
    monkeypatch,
):
    async def fake_get_offer(*args, **kwargs):
        return _offer().model_copy(update={"offer_class": "teacher_authored"})

    async def fail_body(*args, **kwargs):
        raise AssertionError("operator prepare must stop before the body")

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_prepare_loaded_special_offer", fail_body)

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service.prepare_intro_transition_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            operator_subject_id=OTHER_TEACHER_ID,
        )

    assert exc_info.value.code == "special_offer_not_found"
    assert exc_info.value.status_code == 404


async def test_operator_platform_prepare_refuses_an_archived_platform_offer(monkeypatch):
    async def fake_get_offer(*args, **kwargs):
        return _offer(lifecycle_status="archived").model_copy(
            update={"offer_class": "intro_transition"}
        )

    async def fail_body(*args, **kwargs):
        raise AssertionError("operator prepare must stop before the body")

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_prepare_loaded_special_offer", fail_body)

    with pytest.raises(service.SpecialOfferDomainError) as exc_info:
        await service.prepare_intro_transition_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            operator_subject_id=OTHER_TEACHER_ID,
        )

    assert exc_info.value.code == "offer_not_active"


async def test_operator_platform_prepare_runs_the_shared_body_as_the_family_teacher(
    monkeypatch,
):
    platform_offer = _offer().model_copy(update={"offer_class": "intro_transition"})
    calls: list[dict[str, object]] = []

    async def fake_get_offer(*args, **kwargs):
        return platform_offer

    async def record_body(db, offer, *, normalized_special_offer_id, normalized_teacher_id):
        calls.append(
            {
                "offer_id": normalized_special_offer_id,
                "teacher_id": normalized_teacher_id,
                "offer_class": getattr(offer, "offer_class", None),
            }
        )
        return {"lifecycle_status": "active", "sellable": True}

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_prepare_loaded_special_offer", record_body)

    state = await service.prepare_intro_transition_special_offer(
        object(),
        special_offer_id=OFFER_ID,
        operator_subject_id=OTHER_TEACHER_ID,
    )

    assert state == {"lifecycle_status": "active", "sellable": True}
    assert calls == [
        {
            "offer_id": str(OFFER_ID),
            "teacher_id": str(TEACHER_ID),
            "offer_class": "intro_transition",
        }
    ]


async def test_teacher_prepare_still_runs_the_same_shared_body(monkeypatch):
    """Use the same preparation logic behind teacher and operator access checks."""
    calls: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def record_body(db, offer, *, normalized_special_offer_id, normalized_teacher_id):
        calls.append(normalized_teacher_id)
        return {"lifecycle_status": "active"}

    monkeypatch.setattr(service, "get_offer", fake_get_offer)
    monkeypatch.setattr(service, "_prepare_loaded_special_offer", record_body)

    await service.prepare_special_offer(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
    )

    assert calls == [str(TEACHER_ID)]
