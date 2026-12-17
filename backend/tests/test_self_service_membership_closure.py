
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app import db
from app.config import settings
from app.repositories import account_deletion as repo
from app.repositories import memberships
from app.services import account_deletion_service as service
from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")

ACK_CODE = "premium_access_relinquish_acknowledgement_required"
GRANTED_SOURCES = ("invitation", "coupon", "referral", "teacher_manual_grant")
GRANTED_COPY = {
    "invitation": "Ditt medlemskap via inbjudan avslutas direkt när kontot raderas.",
    "coupon": "Ditt medlemskap via kupong avslutas direkt när kontot raderas.",
    "referral": "Ditt medlemskap via värvning avslutas direkt när kontot raderas.",
    "teacher_manual_grant": (
        "Medlemskapet som läraren beviljat avslutas direkt när kontot raderas."
    ),
}
STRIPE_COPY = (
    "Din prenumeration avslutas hos betalleverantören som en del av raderingen. "
    "Du debiteras inte igen, redan betald tid återbetalas inte och åtkomsten "
    "upphör direkt när kontot raderas."
)
STORE_COPY = (
    "Din prenumeration hanteras av App Store eller Google Play. Avsluta den "
    "där först, sedan kan kontot raderas här."
)
SUPPORT_COPY = (
    "Vi kan inte koppla medlemskapet till en betalning på egen hand. Kontakta "
    "support så löser vi det innan kontot raderas."
)


class _Trace:
    """Verify the order of provider operations during a single run."""

    def __init__(self) -> None:
        self.events: list[str] = []
        self.cancel_calls: list[dict] = []
        self.disabled: set[str] = set()


@pytest.fixture
async def world(async_client, monkeypatch):
    async with db.pool.connection() as connection:
        async with connection.transaction(force_rollback=True):

            class TransactionConnection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                async def commit(self):
                    pass

            @asynccontextmanager
            async def shared_connection(*args, **kwargs):
                # A savepoint per checkout mirrors the pool: a raise inside the
                # executor rolls its writes back, a normal exit keeps them.
                async with connection.transaction():
                    yield TransactionConnection()

            monkeypatch.setattr(db.pool, "connection", shared_connection)
            trace = _Trace()

            async def disable_local_user(user_id, **kwargs):
                trace.events.append("provider_disable")
                trace.disabled.add(user_id)

            async def verify_local_user(user_id):
                return {"verified": user_id in trace.disabled}

            async def cancel_intent_must_not_run(user, **kwargs):
                raise AssertionError("cancel_subscription_intent must not be called")

            monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
            monkeypatch.setattr(settings, "account_deletion_executor_enabled", False)
            monkeypatch.setattr(settings, "account_deletion_billing_execution_enabled", False)
            monkeypatch.setattr(service, "_provider_auth_authority_available", lambda: True)
            monkeypatch.setattr(service.supabase_auth, "disable_user", disable_local_user)
            monkeypatch.setattr(
                service.supabase_auth,
                "verify_user_disabled_for_account_deletion",
                verify_local_user,
            )
            monkeypatch.setattr(
                subscription_service, "cancel_subscription_intent", cancel_intent_must_not_run
            )
            original_mutations = repo.execute_account_deletion_app_mutations

            async def traced_mutations(**kwargs):
                trace.events.append("app_mutations")
                return await original_mutations(**kwargs)

            monkeypatch.setattr(repo, "execute_account_deletion_app_mutations", traced_mutations)
            yield {"conn": connection, "trace": trace, "monkeypatch": monkeypatch}


async def _new_subject(world, *, role="learner", email=None):
    user_id = str(uuid4())
    email = email or f"{user_id}@deletion.local.test"
    conn = world["conn"]
    await conn.execute("INSERT INTO auth.users (id, email) VALUES (%s, %s)", (user_id, email))
    await conn.execute(
        """INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
           VALUES (%s, %s, %s, 'completed')""",
        (user_id, email, role),
    )
    await conn.execute(
        "INSERT INTO app.profiles (user_id, display_name, bio) VALUES (%s, 'Hilda Prov', 'bio')",
        (user_id,),
    )
    world["monkeypatch"].setattr(
        settings, "account_deletion_self_service_pilot_subject_allowlist", user_id
    )
    return {"id": user_id, "role": role, "onboarding_state": "completed", "email": email}


async def _membership(world, subject, **fields):
    return await memberships.upsert_membership_record(subject["id"], conn=world["conn"], **fields)


async def _row(world, query, *params):
    cur = await world["conn"].execute(query, params)
    return await cur.fetchone()


async def _run(subject, preflight, *, ack, password=None):
    return await service.execute_or_replay_self_service_deletion_saga(
        subject,
        preflight_digest=preflight["preflight_digest"],
        premium_access_relinquish_acknowledged=ack,
        **({"password": password} if password is not None else {}),
    )


async def _assert_untouched(world, subject):
    state = await _row(
        world,
        "SELECT deletion_state::text, email FROM app.auth_subjects WHERE user_id=%s",
        subject["id"],
    )
    assert state == ("active", subject["email"])
    requests = await _row(
        world, "SELECT count(*) FROM app.account_deletion_requests WHERE subject_user_id=%s", subject["id"]
    )
    assert requests == (0,)
    audit = await _row(
        world,
        "SELECT count(*) FROM app.billing_logs WHERE user_id=%s AND step=%s",
        subject["id"],
        repo.ACCOUNT_DELETION_MEMBERSHIP_AUDIT_STEP,
    )
    assert audit == (0,)


async def _assert_completed(world, subject, result):
    assert result["status"] == "completed", result
    assert result["verification"]["verified"] is True, result["verification"]["failures"]
    assert result["clear_auth"] is True and result["route"] == "landing"
    state = await _row(
        world,
        "SELECT deletion_state::text, email FROM app.auth_subjects WHERE user_id=%s",
        subject["id"],
    )
    assert state == ("tombstoned", None)
    profile = await _row(
        world, "SELECT display_name, bio FROM app.profiles WHERE user_id=%s", subject["id"]
    )
    assert profile == ("Borttaget konto", None)


@pytest.mark.parametrize("source", GRANTED_SOURCES)
async def test_granted_membership_is_retired_by_the_deletion(world, source):
    subject = await _new_subject(world)
    expires = datetime.now(timezone.utc) + timedelta(days=200)
    await _membership(world, subject, status="active", source=source, expires_at=expires)

    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["status"] == "eligible" and preflight["can_execute"] is True
    assert preflight["hard_blockers"] == []
    assert preflight["requires_premium_access_relinquish_acknowledgement"] is True
    [ack] = [item for item in preflight["temporary_blockers"] if item["code"] == ACK_CODE]
    assert ack["message"] == GRANTED_COPY[source]
    assert ack["action"] == "acknowledge_premium_access_relinquish"
    assert all(item.get("action") != "cancel_membership" for item in preflight["temporary_blockers"])
    assert any(item["code"] == "personal_data_erasure_notice" for item in preflight["informational_notices"])

    with pytest.raises(service.AccountDeletionExecutionBlocked) as unacknowledged:
        await _run(subject, preflight, ack=False)
    assert unacknowledged.value.code == ACK_CODE
    await _assert_untouched(world, subject)
    assert (await memberships.get_membership(subject["id"]))["status"] == "active"

    result = await _run(subject, preflight, ack=True)
    await _assert_completed(world, subject, result)
    assert "membership_access_expired" in result["mutations_performed"]
    assert "membership_retirement_audit_logged" in result["mutations_performed"]
    row = await memberships.get_membership(subject["id"])
    assert row["status"] == "expired" and row["source"] == source
    assert row["ended_at"] is not None and row["expires_at"] < expires
    audit = await _row(
        world,
        "SELECT info FROM app.billing_logs WHERE user_id=%s AND step=%s",
        subject["id"],
        repo.ACCOUNT_DELETION_MEMBERSHIP_AUDIT_STEP,
    )
    assert audit is not None
    info = audit[0]
    assert info["operator_path"] == "account_deletion_executor"
    assert info["closure_reason"] == "granted_membership_retired_for_deletion"
    assert info["previous_status"] == "active" and info["new_status"] == "expired"
    assert info["source"] == source and info["stripe_renewal_stopped"] is False
    event = await _row(
        world,
        """SELECT event_metadata FROM app.account_deletion_events
           WHERE subject_user_id=%s AND event_type='billing_resolution_completed'""",
        subject["id"],
    )
    assert event[0]["relinquish_reason"] == "granted_membership_retired_for_deletion"
    assert event[0]["remaining_access_revoked"] is True
    assert world["trace"].cancel_calls == []
    assert world["trace"].events == ["app_mutations", "provider_disable"]


@pytest.mark.parametrize("public_release", [False, True])
async def test_stripe_subscription_is_stopped_then_the_membership_retired(world, public_release):
    subject = await _new_subject(world)
    trace = world["trace"]
    period_end = datetime.now(timezone.utc) + timedelta(days=30)
    await _membership(
        world, subject, status="active", source="purchase", provider="stripe",
        provider_customer_id="cus_deletion_local", provider_subscription_id="sub_deletion_local",
        expires_at=period_end,
    )
    password_checks: list[str] = []
    if public_release:
        world["monkeypatch"].setenv("APP_ENV", "production")
        world["monkeypatch"].setattr(settings, "account_deletion_production_authority", "ratified")
        world["monkeypatch"].setattr(settings, "account_deletion_self_service_execute_enabled", True)
        world["monkeypatch"].setattr(settings, "account_deletion_self_service_internal_only", False)

        async def check_password(user_id, email, password):
            assert (user_id, email, password) == (subject["id"], subject["email"], "local-test-password")
            trace.events.append("password_verified")
            password_checks.append(user_id)
            return True

        world["monkeypatch"].setattr(
            service.supabase_auth, "verify_password_for_account_deletion", check_password
        )

    async def fake_cancel_intent(user, **kwargs):
        assert user == {"id": subject["id"]} and kwargs == {}
        trace.events.append("stripe_cancel_intent")
        trace.cancel_calls.append(dict(user))
        return {
            "ok": True,
            "provider": "stripe",
            "subscription_id": "sub_deletion_local",
            "cancel_at_period_end": True,
            "current_period_end": period_end.isoformat(),
            "provider_mutation_performed": True,
        }

    world["monkeypatch"].setattr(subscription_service, "cancel_subscription_intent", fake_cancel_intent)

    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["status"] == "eligible" and preflight["can_execute"] is True, preflight["hard_blockers"]
    assert preflight["requires_premium_access_relinquish_acknowledgement"] is True
    [ack] = [item for item in preflight["temporary_blockers"] if item["code"] == ACK_CODE]
    assert ack["message"] == STRIPE_COPY
    assert any(item["code"] == "bookkeeping_archive_retention_notice" for item in preflight["archival_notices"])

    password = "local-test-password" if public_release else None
    with pytest.raises(service.AccountDeletionExecutionBlocked) as unacknowledged:
        await _run(subject, preflight, ack=False, password=password)
    assert unacknowledged.value.code == ACK_CODE
    assert trace.cancel_calls == [] and password_checks == []
    await _assert_untouched(world, subject)

    result = await _run(subject, preflight, ack=True, password=password)
    await _assert_completed(world, subject, result)
    expected = (["password_verified"] if public_release else []) + [
        "stripe_cancel_intent", "app_mutations", "provider_disable",
    ]
    assert trace.events == expected
    assert trace.cancel_calls == [{"id": subject["id"]}]
    row = await memberships.get_membership(subject["id"])
    assert row["status"] == "expired" and row["source"] == "purchase"
    assert row["provider_subscription_id"] == "sub_deletion_local"
    assert row["expires_at"] < period_end and row["ended_at"] is not None
    audit = await _row(
        world,
        "SELECT info FROM app.billing_logs WHERE user_id=%s AND step=%s",
        subject["id"],
        repo.ACCOUNT_DELETION_MEMBERSHIP_AUDIT_STEP,
    )
    assert audit[0]["closure_reason"] == "stripe_renewal_stopped_access_relinquished"
    assert audit[0]["stripe_renewal_stopped"] is True
    assert audit[0]["planned_closure_mode"] == service.MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL

    replay = await service.execute_or_replay_self_service_deletion_saga(
        {**subject, "deletion_state": "tombstoned"},
        preflight_digest=preflight["preflight_digest"],
        premium_access_relinquish_acknowledged=False,
    )
    assert replay["replay"] is True and replay["status"] == "completed"
    assert trace.cancel_calls == [{"id": subject["id"]}]


async def test_stripe_cancellation_failure_leaves_the_account_unchanged(world):
    subject = await _new_subject(world)
    await _membership(
        world, subject, status="active", source="purchase", provider="stripe",
        provider_subscription_id="sub_deletion_fails", expires_at=None,
    )

    async def failing_cancel_intent(user, **kwargs):
        world["trace"].events.append("stripe_cancel_intent")
        world["trace"].cancel_calls.append(dict(user))
        raise subscription_service.SubscriptionError("Stripe-fel vid avbokningsintention", status_code=502)

    world["monkeypatch"].setattr(subscription_service, "cancel_subscription_intent", failing_cancel_intent)
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is True
    with pytest.raises(service.AccountDeletionExecutionBlocked) as blocked:
        await _run(subject, preflight, ack=True)
    assert blocked.value.code == "stripe_subscription_cancellation_failed"
    assert blocked.value.details["message"].startswith("Prenumerationen kunde inte avslutas")
    assert world["trace"].cancel_calls == [{"id": subject["id"]}]
    assert world["trace"].events == ["stripe_cancel_intent"]
    await _assert_untouched(world, subject)
    assert (await memberships.get_membership(subject["id"]))["status"] == "active"


async def test_subscription_changed_under_the_lock_fails_closed_before_any_write(world):
    subject = await _new_subject(world)
    await _membership(
        world, subject, status="active", source="purchase", provider="stripe",
        provider_subscription_id="sub_deletion_original", expires_at=None,
    )

    async def cancel_intent_for_other_subscription(user, **kwargs):
        return {"subscription_id": "sub_deletion_replaced", "cancel_at_period_end": True}

    world["monkeypatch"].setattr(
        subscription_service, "cancel_subscription_intent", cancel_intent_for_other_subscription
    )
    preflight = await service.build_self_service_deletion_preflight(subject)
    with pytest.raises(service.AccountDeletionExecutionBlocked) as blocked:
        await _run(subject, preflight, ack=True)
    assert blocked.value.code == "membership_closure_unresolved"
    assert blocked.value.details["reason"] == "membership_closure_unresolved:purchase"
    assert blocked.value.details["message"].startswith("Medlemskapet ändrades")
    await _assert_untouched(world, subject)
    assert world["trace"].disabled == set()


@pytest.mark.parametrize("provider", ["apple_iap", "google_play_billing"])
async def test_store_billed_subscription_still_blocks_without_any_provider_call(world, provider):
    subject = await _new_subject(world)
    await _membership(
        world, subject, status="active", source="purchase", provider=provider,
        provider_subscription_id="2000000123456789", expires_at=None,
    )
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["status"] == "blocked" and preflight["can_execute"] is False
    [blocker] = [item for item in preflight["hard_blockers"] if item["surface"] == "app.memberships"]
    assert blocker["message"] == STORE_COPY
    assert blocker["action"] == "cancel_subscription_with_store_provider"
    assert preflight["requires_premium_access_relinquish_acknowledgement"] is False
    with pytest.raises(service.AccountDeletionExecutionBlocked) as blocked:
        await _run(subject, preflight, ack=True)
    assert blocked.value.code == "self_service_deletion_blocked"
    await _assert_untouched(world, subject)


async def test_purchase_without_a_subscription_reference_asks_for_support(world):
    subject = await _new_subject(world)
    await _membership(world, subject, status="active", source="purchase", expires_at=None)
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["status"] == "blocked"
    [blocker] = [item for item in preflight["hard_blockers"] if item["surface"] == "app.memberships"]
    assert blocker["message"] == SUPPORT_COPY
    assert blocker["code"] == "billing_resolution_required:stale_provider_mapping_recovery_required"


async def test_bookkeeping_archive_survives_keyed_to_the_tombstone(world):
    subject = await _new_subject(world)
    conn = world["conn"]
    period_end = datetime.now(timezone.utc) + timedelta(days=12)
    await _membership(
        world, subject, status="active", source="purchase", provider="stripe",
        provider_customer_id="cus_archive_local", provider_subscription_id="sub_archive_local",
        expires_at=period_end,
    )
    await conn.execute(
        "INSERT INTO app.stripe_customers (user_id, customer_id) VALUES (%s, %s)",
        (subject["id"], "cus_archive_local"),
    )
    order = await _row(
        world,
        """INSERT INTO app.orders (user_id, order_type, amount_cents, status, stripe_subscription_id, stripe_customer_id)
           VALUES (%s, 'subscription', 19900, 'paid', 'sub_archive_local', 'cus_archive_local') RETURNING id::text""",
        subject["id"],
    )
    await conn.execute(
        """INSERT INTO app.payments (order_id, provider, provider_reference, status, amount_cents)
           VALUES (%s, 'stripe', 'in_archive_local', 'paid', 19900)""",
        (order[0],),
    )
    await conn.execute(
        """INSERT INTO app.billing_logs (user_id, related_order_id, step, info)
           VALUES (%s, %s, 'invoice_paid', '{"invoice": "in_archive_local"}'::jsonb)""",
        (subject["id"], order[0]),
    )

    async def fake_cancel_intent(user, **kwargs):
        return {"subscription_id": "sub_archive_local", "cancel_at_period_end": True}

    world["monkeypatch"].setattr(subscription_service, "cancel_subscription_intent", fake_cancel_intent)
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is True, preflight["hard_blockers"]
    archive_codes = {item["code"] for item in preflight["archival_notices"]}
    assert {"billing_history_retained_legal_notice", "bookkeeping_archive_retention_notice"} <= archive_codes

    result = await _run(subject, preflight, ack=True)
    await _assert_completed(world, subject, result)
    verification = result["verification"]
    assert verification["commerce_evidence_preserved"] is True
    assert verification["premium_access_relinquished"] is True
    assert verification["subject_email_cleared"] is True

    archive = await _row(
        world,
        """SELECT
             (SELECT count(*) FROM app.orders WHERE user_id=%s),
             (SELECT count(*) FROM app.payments p JOIN app.orders o ON o.id=p.order_id WHERE o.user_id=%s),
             (SELECT count(*) FROM app.billing_logs WHERE user_id=%s),
             (SELECT count(*) FROM app.stripe_customers WHERE user_id=%s),
             (SELECT count(*) FROM app.memberships WHERE user_id=%s AND status='expired')""",
        subject["id"], subject["id"], subject["id"], subject["id"], subject["id"],
    )
    # one invoice row plus the deletion's own retirement audit row
    assert archive == (1, 1, 2, 1, 1)
    identity = await _row(
        world,
        """SELECT a.email, p.display_name, p.bio
           FROM app.auth_subjects a JOIN app.profiles p ON p.user_id=a.user_id WHERE a.user_id=%s""",
        subject["id"],
    )
    assert identity == (None, "Borttaget konto", None)


async def test_teacher_projection_is_unpublished_with_the_profile(world):
    subject = await _new_subject(world, role="teacher")
    await world["conn"].execute(
        "INSERT INTO app.teacher_identities (teacher_id, short_bio, published) VALUES (%s, 'Jag är lärare', true)",
        (subject["id"],),
    )
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is True, preflight["hard_blockers"]
    result = await _run(subject, preflight, ack=False)
    await _assert_completed(world, subject, result)
    assert "teacher_identity_unpublished" in result["mutations_performed"]
    identity = await _row(
        world, "SELECT published, short_bio FROM app.teacher_identities WHERE teacher_id=%s", subject["id"]
    )
    assert identity == (False, "")


async def test_verifier_fails_closed_when_personal_data_survives(world):
    subject = await _new_subject(world)
    preflight = await service.build_self_service_deletion_preflight(subject)
    result = await _run(subject, preflight, ack=False)
    await _assert_completed(world, subject, result)
    await world["conn"].execute(
        "UPDATE app.auth_subjects SET email=%s WHERE user_id=%s", (subject["email"], subject["id"])
    )
    await world["conn"].execute(
        "INSERT INTO app.teacher_identities (teacher_id, short_bio, published) VALUES (%s, '', true)",
        (subject["id"],),
    )
    verification = await repo.verify_account_deletion_execution(
        user_id=subject["id"], target_media_asset_ids=[], expected_media_asset_count=0,
        expected_auth_events_subject_count=0, expected_auth_events_actor_count=0,
        expected_media_pipeline_event_count=0, expected_profile_exists=True,
        storage_reference_pairs=[], provider_auth_disabled=True, provider_auth_verified=True,
        expected_subject_email_cleared=True,
    )
    assert verification["verified"] is False
    assert {"subject_email_not_cleared", "teacher_identity_personal_projection_remains"} <= set(
        verification["failures"]
    )


def _projection(**overrides):
    base = {
        "classification": "none", "provider": None, "requires_billing_resolution": False,
        "recovery_required": False, "blocked_terminal": False, "failed_retryable": False,
        "storekit_guidance_required": False, "provider_subscription_id": None,
        "membership_status": "active", "membership_source": "invitation",
        "membership_expires_at": None,
    }
    return {**base, **overrides}


@pytest.mark.parametrize(
    "projection, mode",
    [
        (_projection(), service.MEMBERSHIP_CLOSURE_RETIRE_GRANTED),
        (_projection(membership_source="free"), service.MEMBERSHIP_CLOSURE_NONE),
        (_projection(membership_status="expired"), service.MEMBERSHIP_CLOSURE_NONE),
        (
            _projection(
                membership_source="purchase", provider="stripe",
                provider_subscription_id="sub_x", classification="stripe_active_requires_resolution",
                requires_billing_resolution=True,
            ),
            service.MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL,
        ),
        (
            _projection(
                membership_source="purchase", provider="stripe",
                provider_subscription_id="sub_x", classification="stripe_trialing_requires_resolution",
                requires_billing_resolution=True,
            ),
            service.MEMBERSHIP_CLOSURE_STOP_STRIPE_RENEWAL,
        ),
        (
            # an old subscription reference on a granted row is support's, not ours
            _projection(provider="stripe", provider_subscription_id="sub_old",
                        classification="stripe_active_requires_resolution", requires_billing_resolution=True),
            service.MEMBERSHIP_CLOSURE_RECOVERY,
        ),
        (
            # a customer mapping alone never makes a grant renewable
            _projection(provider="stripe", classification="stripe_active_requires_resolution",
                        requires_billing_resolution=True),
            service.MEMBERSHIP_CLOSURE_RETIRE_GRANTED,
        ),
        (
            _projection(membership_source="purchase", provider="apple_iap", provider_subscription_id="1",
                        classification="external_provider_active_requires_resolution",
                        requires_billing_resolution=True, storekit_guidance_required=True),
            service.MEMBERSHIP_CLOSURE_EXTERNAL_PROVIDER,
        ),
        (
            _projection(membership_source="purchase", classification="stale_provider_mapping_recovery_required",
                        requires_billing_resolution=True, recovery_required=True),
            service.MEMBERSHIP_CLOSURE_RECOVERY,
        ),
        (
            _projection(membership_status="canceled", membership_source="purchase",
                        classification="stripe_canceled_no_future_billing_risk",
                        membership_expires_at=datetime(2999, 1, 1, tzinfo=timezone.utc)),
            service.MEMBERSHIP_CLOSURE_RELINQUISH_CANCELED,
        ),
        (
            _projection(membership_status="past_due", membership_source="purchase",
                        classification="stripe_past_due_or_unpaid_retention_notice"),
            service.MEMBERSHIP_CLOSURE_NONE,
        ),
    ],
)
def test_membership_closure_plan_matrix(projection, mode):
    assert service._membership_closure_plan(projection)["mode"] == mode
