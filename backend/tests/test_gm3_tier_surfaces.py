"""Exercise the same checkout path with free and paid memberships."""

from unittest.mock import AsyncMock

import pytest

from app.schemas.billing import SubscriptionInterval
from app.services import subscription_service
from backend.tests.test_onboarding_checkout_attempt_phase2_service import (
    _install_checkout_creation_fakes,
)

pytestmark = pytest.mark.anyio("asyncio")
SUBJECT = "30000000-0000-0000-0000-000000000003"


def _membership(monkeypatch, source):
    row = {"status": "active", "source": source, "expires_at": None}
    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership",
        AsyncMock(return_value=row),
    )
    monkeypatch.setattr(
        subscription_service, "_normalized_checkout_email",
        lambda user: "synthetic-fixture",
    )
    return row


async def test_free_member_reaches_checkout(monkeypatch):
    captured = _install_checkout_creation_fakes(monkeypatch)
    _membership(monkeypatch, "free")
    await subscription_service.create_subscription_checkout(
        {"id": SUBJECT}, SubscriptionInterval.month,
    )
    assert captured["stripe_session_kwargs"]["mode"] == "subscription"


async def test_free_member_is_not_told_to_cancel_a_subscription(monkeypatch):
    _membership(monkeypatch, "free")
    await subscription_service._require_no_active_membership_subscription(SUBJECT)


async def test_free_upgrade_configures_no_trial(monkeypatch):
    captured = _install_checkout_creation_fakes(monkeypatch)
    _membership(monkeypatch, "free")
    await subscription_service.create_subscription_checkout(
        {"id": SUBJECT}, SubscriptionInterval.month,
    )
    data = captured["stripe_session_kwargs"]["subscription_data"]
    assert "trial_period_days" not in data
    assert "trial_settings" not in data


async def test_free_membership_does_not_finish_checkout_recovery(monkeypatch):
    from backend.tests.test_gm7_checkout_commercial_semantics import _UnitPool

    _membership(monkeypatch, "free")
    monkeypatch.setattr(subscription_service, "pool", _UnitPool())
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_ordinary_purchase_snapshot",
        AsyncMock(
            return_value={
                "attempts": [],
                "orders": [],
                "payments": [],
                "orphan_orders": [],
                "customer_mapping": None,
            }
        ),
    )
    result = await subscription_service.get_onboarding_checkout_state(
        {"id": SUBJECT},
        SubscriptionInterval.month,
    )
    assert result.reason == "no_checkout_attempt"
    assert not result.entry_state_refresh_required


async def test_paid_member_still_cannot_buy_a_second_subscription(monkeypatch):
    captured = _install_checkout_creation_fakes(monkeypatch)
    _membership(monkeypatch, "purchase")
    with pytest.raises(subscription_service.SubscriptionError) as refusal:
        await subscription_service.create_subscription_checkout(
            {"id": SUBJECT}, SubscriptionInterval.month,
        )
    assert refusal.value.status_code == 409
    assert str(refusal.value) == (
        "Du har redan ett aktivt medlemskap. Ett konto kan bara ha en "
        "medlemskapsprenumeration i taget — säg upp den befintliga först om du "
        "vill byta."
    )
    assert "stripe_session_kwargs" not in captured
    assert "create_order" not in captured


async def test_free_permanent_conversation_write_is_withheld(monkeypatch):
    from app.services import classroom_conversation_service as service
    from backend.tests.test_classroom_conversation_phase7 import (
        test_post_message_uses_backend_identity_and_ordering as existing_guard,
    )
    _membership(monkeypatch, "free")
    with pytest.raises(service.ConversationForbiddenError, match="membership_upgrade_required"):
        await existing_guard(monkeypatch)


async def test_paid_permanent_conversation_write_is_unchanged(monkeypatch):
    from backend.tests.test_classroom_conversation_phase7 import (
        test_post_message_uses_backend_identity_and_ordering as existing_guard,
    )
    _membership(monkeypatch, "purchase")
    await existing_guard(monkeypatch)


async def test_free_material_download_is_withheld(monkeypatch):
    from app.services import classroom_course_material_service as service
    from backend.tests.test_classroom_course_material_phase8 import (
        test_download_authorization_signing_and_opened_state as existing_guard,
    )
    _membership(monkeypatch, "free")
    with pytest.raises(service.CourseMaterialForbiddenError, match="membership_upgrade_required"):
        await existing_guard(monkeypatch)


async def test_paid_material_download_is_unchanged(monkeypatch):
    from backend.tests.test_classroom_course_material_phase8 import (
        test_download_authorization_signing_and_opened_state as existing_guard,
    )
    _membership(monkeypatch, "purchase")
    await existing_guard(monkeypatch)


async def test_free_replay_media_is_withheld(monkeypatch):
    from app.services import learner_replay_surface_service as service
    from backend.tests.test_learner_replay_media_token_cg11_6db import _wire
    _wire(monkeypatch)
    _membership(monkeypatch, "free")
    from app.services.membership_access import read_current_membership_tier
    monkeypatch.setattr(service, "read_current_membership_tier", read_current_membership_tier)
    delivery = await service.read_media_delivery_for_subject(
        classroom_id="classroom-fixture", replay_id="replay-fixture",
        user_id=SUBJECT, member_reference=None,
    )
    assert delivery is None


async def test_paid_replay_delivery_is_byte_identical(monkeypatch):
    from backend.tests.test_learner_replay_media_token_cg11_6db import (
        test_without_the_parameter_the_body_is_byte_identical as existing_guard,
    )
    _membership(monkeypatch, "purchase")
    await existing_guard(monkeypatch)


async def test_free_membership_is_not_paid_settlement_evidence(monkeypatch):
    _membership(monkeypatch, "free")
    monkeypatch.setattr(subscription_service.payments_repo, "get_latest_payment_for_order",
                        AsyncMock(return_value={"status": "paid"}))
    assert not await subscription_service._membership_checkout_effect_applied(
        order={"id": "fixture-order", "user_id": SUBJECT, "status": "paid"}, payload={},
    )


async def test_free_upgrade_settles_paid_membership_and_is_idempotent(monkeypatch):
    from app import db
    from backend.tests.test_membership_settlement_second_subscription_guard import (
        _seed_duplicate_membership_shape, _cleanup, _second_checkout_payload,
    )
    monkeypatch.setattr(subscription_service, "sync_onboarding_state", AsyncMock())
    async with db.pool.connection() as conn:
        seeded = await _seed_duplicate_membership_shape(conn, label="gm3-upgrade")
        await conn.execute(
            """UPDATE app.memberships SET source='free', expires_at=NULL,
               provider=NULL, provider_customer_id=NULL, provider_subscription_id=NULL
               WHERE user_id=%s""", (seeded["user_id"],),
        )
    try:
        order = {"id": seeded["second_order_id"], "user_id": seeded["user_id"]}
        payload = _second_checkout_payload(seeded)
        first = await subscription_service._settle_membership_checkout_session(order=order, payload=payload)
        again = await subscription_service._settle_membership_checkout_session(order=order, payload=payload)
        assert first["membership_activated"]
        assert first["payment_recorded"]
        assert not again["payment_recorded"]
        row = await subscription_service.memberships_repo.get_membership(seeded["user_id"])
        assert row["source"] == "purchase"
        assert row["provider_subscription_id"] == payload["subscription"]
    finally:
        async with db.pool.connection() as conn:
            await _cleanup(conn, seeded)


async def test_entry_election_is_separate_from_membership_and_does_not_replace_paid():
    from app import db
    from app.repositories import memberships, membership_tier_elections
    from app.services import membership_tier_election_service as service
    from backend.tests.test_membership_settlement_second_subscription_guard import (
        _seed_duplicate_membership_shape, _cleanup,
    )
    async with db.pool.connection() as conn:
        seeded = await _seed_duplicate_membership_shape(conn, label="gm3-election")
    user_id = str(seeded["user_id"])
    try:
        before = await memberships.get_membership(user_id)
        await service.elect_tier(user_id, "free")
        assert await memberships.get_membership(user_id) == before
        assert await membership_tier_elections.read_election(user_id) is None
        async with db.pool.connection() as conn:
            await conn.execute("DELETE FROM app.memberships WHERE user_id=%s", (user_id,))
        await service.elect_tier(user_id, "paid")
        assert await membership_tier_elections.read_election(user_id) == "paid"
        assert await memberships.get_membership(user_id) is None
        await service.elect_tier(user_id, "free")
        row = await memberships.get_membership(user_id)
        assert row["source"] == "free" and row["status"] == "active"
        assert row["expires_at"] is None
        assert row["provider"] is None and row["provider_subscription_id"] is None
    finally:
        async with db.pool.connection() as conn:
            await conn.execute("DELETE FROM app.membership_tier_elections WHERE user_id=%s", (user_id,))
            await _cleanup(conn, seeded)


async def test_entry_state_offers_upgrade_to_an_active_free_member(async_client, monkeypatch):
    from backend.tests.test_entry_state import _get_entry_state, _current_user
    response = await _get_entry_state(
        async_client, monkeypatch, current_user=_current_user(),
        membership={"status": "active", "source": "free", "expires_at": None},
    )
    data = response.json()
    assert data["membership"]["can_purchase"]
    assert data["can_enter_app"] and not data["needs_payment"]
    assert not data["needs_tier_election"]


async def test_entry_state_requires_explicit_election_before_first_checkout(async_client, monkeypatch):
    from backend.tests.test_entry_state import _get_entry_state, _current_user
    response = await _get_entry_state(
        async_client, monkeypatch, current_user=_current_user(), membership=None,
    )
    assert response.json()["needs_tier_election"]
    chosen = await _get_entry_state(
        async_client, monkeypatch, current_user=_current_user(), membership=None, elected_tier="paid",
    )
    assert not chosen.json()["needs_tier_election"]
    assert chosen.json()["needs_payment"]


async def test_free_member_still_reads_permanent_conversation(monkeypatch, caplog):
    from backend.tests.test_classroom_conversation_phase7 import (
        test_conversation_empty_projection_is_backend_owned as guard,
    )
    _membership(monkeypatch, "free")
    await guard(monkeypatch, caplog)


async def test_free_member_still_sees_real_package_lesson_and_exercise_names(monkeypatch):
    from backend.tests import test_special_offer_discovery_projection as existing
    await existing._install_projection_fakes(
        monkeypatch, offer_row=existing._offer_row(),
        membership_row={"status": "active", "source": "free", "expires_at": None},
    )
    view = await existing.service.read_special_offer_package_view(
        existing._uuid(1), current_user={"id": str(existing._uuid(901)), "role": "member"},
    )
    payload = view.model_dump(mode="json")
    assert payload["structure_visibility"] == "member_named"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["courses"][0]["lessons"][0]["exercises"][0]["label"] == "Beskyddscirkel"


async def test_free_intro_courses_remain_serial_and_all_lessons_completable(async_client, monkeypatch):
    from backend.tests import test_intro_course_backend_enforcement_integration as existing
    grant = existing._grant_app_entry

    async def free_grant(client, headers, user_id):
        await grant(client, headers, user_id)
        async with existing.db.pool.connection() as conn:
            await conn.execute(
                """UPDATE app.memberships SET source='free', expires_at=NULL,
                   provider=NULL, provider_customer_id=NULL, provider_subscription_id=NULL
                   WHERE user_id=%s""", (user_id,),
            )

    monkeypatch.setattr(existing, "_grant_app_entry", free_grant)
    await existing.test_intro_selection_unlocks_once_the_drip_is_finished(async_client)


async def test_free_member_keeps_access_to_the_classroom_opened_by_her_course(monkeypatch):
    from backend.tests import test_classroom_access_phase3 as existing
    _membership(monkeypatch, "free")
    course_row = existing._course_row

    def intro_row(*args, **kwargs):
        row = course_row(*args, **kwargs)
        row["required_enrollment_source"] = "intro"
        return row

    monkeypatch.setattr(existing, "_course_row", intro_row)
    existing._install_access_basis(monkeypatch, accessible_course_ids={existing.COURSE_A_ID})
    evaluation = await existing.classroom_projection_service.read_classroom_access(
        existing.CLASSROOM_ID, user_id=existing.USER_ID, subject_role="learner",
    )
    assert evaluation.access.allowed
    assert len(evaluation.authorized_courses) == 1
    assert str(evaluation.authorized_courses[0].course_id) == existing.COURSE_A_ID
    assert evaluation.authorized_courses[0].progression_label == "Introduktion"


async def test_offer_reads_checkout_price_authority_without_duplicating_price(monkeypatch):
    from types import SimpleNamespace
    from app.services import membership_offer_service as offers
    context = SimpleNamespace(secret_key=None)
    calls = []
    monkeypatch.setattr(offers.stripe_mode, "resolve_stripe_context", lambda: context)

    def resolve(interval, actual_context):
        assert actual_context is context
        calls.append(interval.value)
        return SimpleNamespace(price_id=interval.value)

    async def accessible(config, actual_context):
        assert actual_context is context
        return {"unit_amount": 41725, "currency": "sek", "product": {"name": "Auktoritetens erbjudande"},
                "recurring": {"interval": config.price_id, "interval_count": 1}}

    monkeypatch.setattr(offers.stripe_mode, "resolve_membership_price", resolve)
    monkeypatch.setattr(offers.stripe_mode, "ensure_price_accessible", accessible)
    result = await offers.read_membership_offers()
    assert calls == [interval.value for interval in SubscriptionInterval]
    assert all(offer["amount_minor"] == 41725 for offer in result)
    assert all(offer["name"] == "Auktoritetens erbjudande" for offer in result)


async def test_free_election_stamps_effective_at_with_the_database_clock(monkeypatch):
    """Use database time for the free membership effective_at timestamp."""
    from uuid import uuid4

    from app import db
    from app.repositories import membership_support, memberships
    from app.services import membership_tier_election_service as service

    user_id = str(uuid4())
    async with db.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO auth.users (id, email) VALUES (%s, %s)",
            (user_id, f"gm3-db-clock-{user_id}@example.test"),
        )
        await conn.execute(
            "INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state) "
            "VALUES (%s, %s, 'learner', 'completed')",
            (user_id, f"gm3-db-clock-{user_id}@example.test"),
        )
        await conn.commit()

    original = membership_support.read_decision_clock
    read: list = []

    async def database_clock(*, conn):
        moment = await original(conn=conn)
        read.append(moment)
        return moment

    monkeypatch.setattr(membership_support, "read_decision_clock", database_clock)
    try:
        await service.elect_tier(user_id, "free")
        row = await memberships.get_membership(user_id)
        assert row["source"] == "free" and row["status"] == "active"
        assert len(read) == 1
        assert row["effective_at"] == read[0]
    finally:
        async with db.pool.connection() as conn:
            await conn.execute(
                "DELETE FROM app.membership_tier_elections WHERE user_id = %s",
                (user_id,),
            )
            await conn.execute("DELETE FROM app.memberships WHERE user_id = %s", (user_id,))
            await conn.commit()
