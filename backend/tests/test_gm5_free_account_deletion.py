"""Account deletion clears the tier selection, including for free members."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app import auth, db
from app.config import settings
from app.repositories import account_deletion as repo
from app.repositories import memberships, membership_tier_elections
from app.routes import entry_state
from app.services import account_deletion_service as service

pytestmark = pytest.mark.anyio("asyncio")

PAID_ACKNOWLEDGEMENT = {
    "code": "premium_access_relinquish_acknowledgement_required",
    "action": "acknowledge_premium_access_relinquish",
    "message": (
        "Din prenumeration avslutas hos betalleverantören som en del av raderingen. "
        "Du debiteras inte igen, redan betald tid återbetalas inte och åtkomsten "
        "upphör direkt när kontot raderas."
    ),
}


@pytest.fixture
async def subject(async_client, monkeypatch):
    # Roll back SQL changes including append-only test events.
    async with db.pool.connection() as connection:
        async with connection.transaction(force_rollback=True):
            class TransactionConnection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                async def commit(self):
                    pass

            @asynccontextmanager
            async def shared_connection(*args, **kwargs):
                yield TransactionConnection()

            monkeypatch.setattr(db.pool, "connection", shared_connection)
            user_id = str(uuid4())
            await connection.execute("INSERT INTO auth.users (id) VALUES (%s)", (user_id,))
            await connection.execute(
                """INSERT INTO app.auth_subjects (user_id, role, onboarding_state)
                   VALUES (%s, 'learner', 'completed')
                   ON CONFLICT (user_id) DO UPDATE SET onboarding_state='completed'""",
                (user_id,),
            )
            await connection.execute(
                """INSERT INTO app.profiles (user_id, display_name)
                   VALUES (%s, 'GM5') ON CONFLICT (user_id) DO NOTHING""",
                (user_id,),
            )
            await memberships.upsert_membership_record(
                user_id, status="active", source="free", conn=connection,
            )
            await membership_tier_elections.record_election(user_id, "free", conn=connection)
            monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
            monkeypatch.setattr(settings, "account_deletion_self_service_pilot_subject_allowlist", user_id)
            monkeypatch.setattr(entry_state, "_free_learner_app_entry_access_enabled", lambda: False)
            yield {"id": user_id, "role": "learner", "onboarding_state": "completed"}


async def test_free_subject_reaches_executable_deletion(subject):
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is True, preflight["hard_blockers"]
    assert preflight["status"] == "eligible"
    assert not preflight["hard_blockers"]
    assert not preflight["requires_premium_access_relinquish_acknowledgement"]


async def test_paid_row_enters_relinquish_flow_when_held_tier_changes(subject):
    # Test both tiers on the same subject to isolate the effect of the membership row.
    free = await service.build_self_service_deletion_preflight(subject)
    await memberships.upsert_membership_record(
        subject["id"], status="active", source="purchase", provider="stripe",
        provider_subscription_id="sub_gm5_synthetic", expires_at=None,
    )
    paid = await service.build_self_service_deletion_preflight(subject)
    assert paid["hard_blockers"] == []
    assert paid["can_execute"] is True
    assert paid["requires_premium_access_relinquish_acknowledgement"] is True
    acknowledgement = paid["temporary_blockers"][0]
    assert {key: acknowledgement[key] for key in PAID_ACKNOWLEDGEMENT} == PAID_ACKNOWLEDGEMENT
    assert free["hard_blockers"] == []
    assert free["can_execute"] is True
    assert free["requires_premium_access_relinquish_acknowledgement"] is False


async def test_no_free_surface_requires_membership_cancellation(subject):
    preflight = await service.build_self_service_deletion_preflight(subject)
    entry = await entry_state.build_entry_state(subject)
    assert not entry.membership.get("can_cancel", False)
    items = [
        item
        for group in ("hard_blockers", "temporary_blockers", "archival_notices", "informational_notices")
        for item in preflight[group]
    ]
    assert all(item.get("action") != "cancel_membership" for item in items)
    assert all("avsluta medlemskapet" not in item["message"].lower() for item in items)


async def _mutate(subject):
    dry_run = await service.build_account_deletion_dry_run(
        user_id=subject["id"],
        actor_user_id=subject["id"],
    )
    return await repo.execute_account_deletion_app_mutations(
        user_id=subject["id"],
        actor_user_id=subject["id"],
        request_reason="gm5_synthetic_disposition_verification",
        dry_run_digest=dry_run["dry_run_digest"],
        target_snapshot=dry_run["target"],
        anonymized_display_name="Borttaget konto",
    )


async def _verify(subject):
    return await repo.verify_account_deletion_execution(
        user_id=subject["id"],
        target_media_asset_ids=[],
        expected_media_asset_count=0,
        expected_auth_events_subject_count=0,
        expected_auth_events_actor_count=0,
        expected_media_pipeline_event_count=0,
        expected_profile_exists=True,
        storage_reference_pairs=[],
        provider_auth_disabled=True,
        provider_auth_verified=True,
    )


async def test_election_erased_with_membership_and_other_subject_preserved(subject):
    other_id = str(uuid4())
    async with db.pool.connection() as conn:
        await conn.execute("INSERT INTO app.auth_subjects (user_id, role) VALUES (%s, 'learner')", (other_id,))
        await membership_tier_elections.record_election(other_id, "paid", conn=conn)
    try:
        before = await memberships.get_membership(subject["id"])
        result = await _mutate(subject)
        assert result["subject_tombstoned"]
        assert result["deletes_performed"] is True
        snapshot = await repo.fetch_account_deletion_lifecycle_snapshot(user_id=subject["id"])
        event = next(event for event in snapshot["events"] if event["event_type"] == "app_subject_tombstoned")
        metadata = event["event_metadata"]
        assert metadata["membership_tier_elections_deleted_count"] == 1
        assert metadata["membership_tier_elections_disposition"] == "hard-delete-safe"
        assert "elected_tier" not in metadata and "elected_at" not in metadata
        assert await membership_tier_elections.read_election(subject["id"]) is None
        assert await membership_tier_elections.read_election(other_id) == "paid"
        assert await memberships.get_membership(subject["id"]) == before
        dependencies = await repo.inspect_dependency_graph(subject["id"])
        election = next(row for row in dependencies if row["surface"] == "app.membership_tier_elections")
        assert election["classification"] == "HARD_DELETE_SAFE"
        assert election["row_count"] == 0
        assert (await _verify(subject))["verified"] is True
    finally:
        async with db.pool.connection() as conn:
            await conn.execute("DELETE FROM app.membership_tier_elections WHERE user_id=%s", (other_id,))
            await conn.execute("DELETE FROM app.auth_subjects WHERE user_id=%s", (other_id,))


async def test_surviving_election_prevents_verified_completion(subject):
    await _mutate(subject)
    async with db.pool.connection() as conn:
        await membership_tier_elections.record_election(subject["id"], "free", conn=conn)
    verification = await _verify(subject)
    assert verification["verified"] is False
    assert "membership_tier_elections_remain" in verification["failures"]


async def test_campaign_link_erased_and_unrelated_visit_preserved(subject):
    target_token, other_token = uuid4().hex * 2, uuid4().hex * 2
    async with db.pool.connection() as conn:
        await conn.execute(
            """INSERT INTO app.marketing_attribution
            (token_hash,campaign_id,adset_id,ad_id,consent_version,user_id,registered_at)
            VALUES (%s,'12345','23456','34567',3,%s,now()),
                   (%s,'12345','23456','34567',3,NULL,NULL)""",
            (target_token, subject['id'], other_token),
        )
    await _mutate(subject)
    verification = await _verify(subject)
    assert verification['verified'] is True
    assert verification['marketing_attribution_remaining'] == 0
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(
            "SELECT token_hash FROM app.marketing_attribution WHERE token_hash IN (%s,%s)",
            (target_token, other_token))).fetchall()
        assert len(rows) == 1 and rows[0][0] == other_token
        # Verification fails closed if a future buggy writer restores a link.
        await conn.execute("""UPDATE app.marketing_attribution SET user_id=%s,registered_at=now()
            WHERE token_hash=%s""", (subject['id'], other_token))
    verification = await _verify(subject)
    assert verification['verified'] is False
    assert 'marketing_attribution_erasure_not_proven' in verification['failures']


@pytest.mark.parametrize("reference", ["user_id", "referrer_user_id"])
async def test_unresolved_acquisition_reference_blocks_deletion(subject, reference):
    async with db.pool.connection() as conn:
        from psycopg import sql
        await conn.execute(
            sql.SQL("""INSERT INTO app.acquisition_intents
            ({}, anonymous_token_hash, originating_path, destination_path, expires_at, status)
            VALUES (%s, %s, '/', '/signup', now() + interval '1 hour', %s)""").format(sql.Identifier(reference)),
            (subject["id"], uuid4().hex * 2,
             "bound_to_user" if reference == "user_id" else "created"))
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is False
    assert any(item["surface"] == "app.acquisition_intents" for item in preflight["hard_blockers"])


@pytest.mark.parametrize("public_release", [False, True])
@pytest.mark.parametrize("canceled_paid_access", [False, True])
async def test_self_service_saga_completes_and_replays(
    subject, monkeypatch, public_release, canceled_paid_access
):
    disabled_subjects = set()
    password_checks = []
    # Public self-service must not need the operator or billing executors.
    monkeypatch.setattr(settings, "account_deletion_executor_enabled", False)
    monkeypatch.setattr(settings, "account_deletion_billing_execution_enabled", False)
    if public_release:
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setattr(settings, "account_deletion_production_authority", "ratified")
        monkeypatch.setattr(settings, "account_deletion_self_service_execute_enabled", True)
        monkeypatch.setattr(settings, "account_deletion_self_service_internal_only", False)
        async with db.pool.connection() as conn:
            await conn.execute("UPDATE auth.users SET email='deletion-test@example.test' WHERE id=%s", (subject["id"],))
            await conn.execute(
                "UPDATE app.auth_subjects SET email='deletion-test@example.test' WHERE user_id=%s",
                (subject["id"],),
            )

        async def check_password(user_id, email, password):
            assert user_id == subject["id"]
            assert email == "deletion-test@example.test" and password == "local-test-password"
            password_checks.append(subject["id"])
            return True

        monkeypatch.setattr(service.supabase_auth, "verify_password_for_account_deletion", check_password)

    async def disable_local_user(user_id, **kwargs):
        assert user_id == subject["id"]
        disabled_subjects.add(user_id)

    async def verify_local_user(user_id):
        return {"verified": user_id in disabled_subjects}

    monkeypatch.setattr(service, "_provider_auth_authority_available", lambda: True)
    monkeypatch.setattr(service.supabase_auth, "disable_user", disable_local_user)
    monkeypatch.setattr(service.supabase_auth, "verify_user_disabled_for_account_deletion", verify_local_user)
    if canceled_paid_access:
        period_end = datetime.now(timezone.utc) + timedelta(days=30)
        await memberships.upsert_membership_record(
            subject["id"], status="active", source="purchase", provider="stripe",
            provider_subscription_id="sub_deletion_local_test", expires_at=period_end,
        )
        active = await service.build_self_service_deletion_preflight(subject)
        assert active["can_execute"] is True
        assert active["hard_blockers"] == []
        assert active["requires_premium_access_relinquish_acknowledgement"] is True
        assert disabled_subjects == set() and password_checks == []
        # This is the local canonical state after confirmed Stripe cancellation.
        # No live payment provider is contacted by this database-backed test.
        await memberships.upsert_membership_record(
            subject["id"], status="canceled", source="purchase", provider="stripe",
            provider_subscription_id="sub_deletion_local_test", expires_at=period_end,
        )
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is True, preflight["hard_blockers"]
    assert preflight["requires_premium_access_relinquish_acknowledgement"] is canceled_paid_access
    if canceled_paid_access:
        with pytest.raises(service.AccountDeletionExecutionBlocked) as unacknowledged:
            await service.execute_or_replay_self_service_deletion_saga(
                subject, preflight_digest=preflight["preflight_digest"],
                premium_access_relinquish_acknowledged=False,
                password="local-test-password" if public_release else None,
            )
        assert unacknowledged.value.code == "premium_access_relinquish_acknowledgement_required"
        assert disabled_subjects == set() and password_checks == []
        retained = await memberships.get_membership(subject["id"])
        assert retained["expires_at"] == period_end
    result = await service.execute_or_replay_self_service_deletion_saga(
        subject,
        preflight_digest=preflight["preflight_digest"],
        premium_access_relinquish_acknowledged=canceled_paid_access,
        password="local-test-password" if public_release else None,
    )
    assert result["status"] == "completed"
    assert result["verification"]["verified"] is True
    assert result["clear_auth"] is True and result["route"] == "landing"
    assert await membership_tier_elections.read_election(subject["id"]) is None
    retained = await memberships.get_membership(subject["id"])
    if canceled_paid_access:
        assert retained["source"] == "purchase" and retained["status"] == "expired"
        assert retained["expires_at"] < period_end
        assert retained["provider_subscription_id"] == "sub_deletion_local_test"
        assert "membership_access_expired" in result["mutations_performed"]
    else:
        assert retained["source"] == "free" and retained["expires_at"] is None
        assert retained["canceled_at"] is None
    with pytest.raises(ValueError, match="not active"):
        await auth._build_current_user(subject["id"], {})
    replay = await service.execute_or_replay_self_service_deletion_saga(
        {**subject, "deletion_state": "tombstoned"},
        preflight_digest=preflight["preflight_digest"],
        premium_access_relinquish_acknowledged=False,
    )
    assert replay["replay"] is True and replay["clear_auth"] is True
    assert len(password_checks) == int(public_release)


@pytest.mark.parametrize("status", ["past_due", "unpaid"])
async def test_existing_billing_notices_remain_nonblocking(subject, monkeypatch, status):
    original = repo.read_billing_projection_inputs

    async def inputs(user_id):
        return {**await original(user_id), "membership_status": status, "membership_source": "purchase"}

    monkeypatch.setattr(repo, "read_billing_projection_inputs", inputs)
    projection = await service.build_account_deletion_billing_projection(user_id=subject["id"])
    taxonomy = service._self_service_taxonomy_from_dry_run({"billing_projection": projection})
    assert taxonomy["can_execute_from_taxonomy"] is True
    assert taxonomy["archival_notices"][0]["message"] == (
        "Det finns en tidigare obetald debitering kopplad till medlemskapet. " "Kontot kan fortfarande raderas."
    )


async def test_free_row_does_not_bypass_independent_paid_billing(subject, monkeypatch):
    original = repo.read_billing_projection_inputs

    async def inputs(user_id):
        return {
            **await original(user_id),
            "billing_resolution_status": "resolution_required",
            "billing_resolution_provider": "stripe",
            "order_count": 1,
        }

    monkeypatch.setattr(repo, "read_billing_projection_inputs", inputs)
    preflight = await service.build_self_service_deletion_preflight(subject)
    assert preflight["can_execute"] is False
    assert preflight["hard_blockers"][0]["action"] == "resolve_membership_or_billing_state"
    assert preflight["hard_blockers"][0]["code"] == "billing_resolution_required:stripe_active_requires_resolution"
