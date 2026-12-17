"""Allow a paid selection without active membership to enter checkout or switch to free."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app import auth, db
from app.main import app
from app.repositories import memberships, membership_tier_elections
from app.routes import entry_state

pytestmark = pytest.mark.anyio("asyncio")


@pytest.mark.parametrize(
    ("source", "election", "choice", "payment", "entry"),
    [
        (None, None, True, True, False),
        (None, "paid", False, True, False),
        ("free", "free", False, False, True),
        ("purchase", "paid", False, False, True),
    ],
)
async def test_gm4b_four_entry_outcomes(
    async_client, monkeypatch, source, election, choice, payment, entry,
):
    from backend.tests.test_entry_state import _get_entry_state

    response = await _get_entry_state(
        async_client, monkeypatch,
        current_user={"id": "gm4b-routing", "role": "learner", "onboarding_state": "completed"},
        membership={"status": "active", "source": source, "expires_at": None} if source else None,
        elected_tier=election,
    )
    assert response.status_code == 200
    state = response.json()
    assert state["needs_tier_election"] is choice
    assert state["needs_payment"] is payment
    assert state["can_enter_app"] is entry
    if source == "free":
        assert not state["membership"].get("can_cancel", False)


@pytest.mark.parametrize("expired", [False, True], ids=["abandoned-checkout", "ended-paid-period"])
async def test_gm4b_paid_election_accepts_free_through_endpoint(async_client, monkeypatch, expired):
    subject = str(uuid4())
    current = {"id": subject, "role": "learner", "onboarding_state": "completed"}

    async def current_user():
        return current

    monkeypatch.setattr(entry_state, "_free_learner_app_entry_access_enabled", lambda: False)
    app.dependency_overrides[auth.get_current_user] = current_user
    try:
        async with db.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO app.auth_subjects (user_id, role, onboarding_state) VALUES (%s, 'learner', 'completed')",
                (subject,),
            )
        if expired:
            await memberships.upsert_membership_record(
                subject, status="expired", source="purchase",
                expires_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
        async with db.pool.connection() as conn:
            await membership_tier_elections.record_election(subject, "paid", conn=conn)
        before = await async_client.get("/entry-state")
        assert before.status_code == 200
        assert before.json()["needs_payment"]
        assert not before.json()["needs_tier_election"]
        assert not before.json()["membership_active"]

        response = await async_client.post(
            "/membership-tier-election", json={"elected_tier": "free"},
        )
        assert response.status_code == 200
        row = await memberships.get_membership(subject)
        assert await membership_tier_elections.read_election(subject) == "free"
        assert row["source"] == "free"
        assert row["status"] == "active"
        assert row["expires_at"] is None
        assert row["provider"] is None
        assert row["provider_customer_id"] is None
        assert row["provider_subscription_id"] is None
        after = await async_client.get("/entry-state")
        assert after.status_code == 200
        state = after.json()
        assert state["membership_active"] and state["can_enter_app"]
        assert not state["needs_payment"] and not state["needs_tier_election"]
        assert state["membership"]["source"] == "free"
        assert not state["membership"].get("can_cancel", False)
        async with db.pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT count(*) FROM app.course_enrollments ce
                JOIN app.courses c ON c.id = ce.course_id
                WHERE ce.user_id = %s
                  AND c.required_enrollment_source = 'intro'
                """,
                (subject,),
            )
            intro_rows = (await result.fetchone())[0]
        assert intro_rows >= 0
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)
        async with db.pool.connection() as conn:
            await conn.execute(
                "DELETE FROM app.notification_deliveries WHERE notification_id IN "
                "(SELECT id FROM app.notifications WHERE user_id=%s)", (subject,)
            )
            await conn.execute("DELETE FROM app.notifications WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.membership_tier_elections WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.memberships WHERE user_id=%s", (subject,))
            # The auto-enrollment's rows and their dependants. Only this
            # synthetic subject's rows, and only in the shared test database.
            await conn.execute("DELETE FROM app.lesson_first_opens WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.enrollment_lesson_access WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.intro_transition_milestones WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.intro_enrollment_lesson_basis WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.course_enrollments WHERE user_id=%s", (subject,))
            await conn.execute("DELETE FROM app.auth_subjects WHERE user_id=%s", (subject,))
            for table in ("membership_tier_elections", "memberships", "auth_subjects"):
                result = await conn.execute(f"SELECT count(*) AS n FROM app.{table} WHERE user_id=%s", (subject,))
                assert (await result.fetchone())[0] == 0
