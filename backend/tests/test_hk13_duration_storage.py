"""Test transaction boundaries and fixed operator periods against a local test database."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from psycopg.rows import dict_row

from app import db
from app.repositories import memberships as memberships_repo
from app.services import e2e_trace_service, membership_grant_service
from tests.utils import register_user

pytestmark = pytest.mark.anyio("asyncio")


async def _delete_test_user(user_id: str) -> None:
    async with db.pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("DELETE FROM auth.users WHERE id = %s", (user_id,))
        await conn.commit()


async def _seed_twenty_days(user_id: str, moment: datetime) -> dict:
    return await memberships_repo.upsert_membership_record(
        user_id,
        status="active",
        source="coupon",
        effective_at=moment - timedelta(days=10),
        expires_at=moment + timedelta(days=20),
    )


async def test_databas_loggfel_rullar_tillbaka_medlemsandringen(async_client, monkeypatch):
    """Roll back membership changes when logging fails."""
    registration = await register_user(async_client)
    user_id = str(registration[1])
    del registration
    moment = datetime.now(timezone.utc)
    step = "hk13_transaktion_avsiktligt_loggfel"
    real_log = membership_grant_service.membership_support_repo.insert_billing_log

    async def fail_delivery_log(**kwargs):
        if kwargs["step"] == step:
            raise RuntimeError('intentional log failure after membership write')
        await real_log(**kwargs)

    monkeypatch.setattr(membership_grant_service, "_utc_now", lambda: moment, raising=False)
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", AsyncMock())
    try:
        original = await _seed_twenty_days(user_id, moment)
        monkeypatch.setattr(
            membership_grant_service.membership_support_repo,
            "insert_billing_log",
            fail_delivery_log,
        )

        with pytest.raises(RuntimeError, match='intentional log failure after membership write'):
            await membership_grant_service.grant_non_purchase_membership(
                user_id=user_id,
                source="referral",
                effective_at=moment,
                expires_at=moment + timedelta(days=30),
                audit_step=step,
                audit_info={"referral_id": str(uuid4())},
            )

        retained = await memberships_repo.get_membership(user_id)
        assert retained is not None
        assert retained["expires_at"] == original["expires_at"], (
            'membership committed despite a failed delivery log'
        )
        assert retained["source"] == original["source"]
        async with db.pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT count(*) FROM app.billing_logs WHERE user_id = %s AND step = %s",
                    (user_id, step),
                )
                assert (await cur.fetchone())[0] == 0
    finally:
        await _delete_test_user(user_id)


async def test_databas_a_b_aterleverans_a_bevarar_tva_leveranser(async_client, monkeypatch):
    """Persist two gifts, replay the first and expect 60 days with two delivery records."""
    registration = await register_user(async_client)
    user_id = str(registration[1])
    del registration
    moment = datetime.now(timezone.utc)
    delivery_a, delivery_b = str(uuid4()), str(uuid4())
    monkeypatch.setattr(membership_grant_service, "_utc_now", lambda: moment, raising=False)
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", AsyncMock())
    try:
        await _seed_twenty_days(user_id, moment)
        for delivery, days, step in (
            (delivery_a, 30, "hk13_databas_forsta_a"),
            (delivery_b, 10, "hk13_databas_mellanliggande_b"),
            (delivery_a, 30, "hk13_databas_ny_loggrubrik_for_a"),
        ):
            await membership_grant_service.grant_non_purchase_membership(
                user_id=user_id,
                source="referral",
                effective_at=moment,
                expires_at=moment + timedelta(days=days),
                audit_step=step,
                audit_info={"referral_id": delivery},
            )

        membership = await memberships_repo.get_membership(user_id)
        assert membership is not None
        assert membership["expires_at"] == moment + timedelta(days=60), (
            f"days after A/B/A: {(membership['expires_at'] - moment).total_seconds() / 86400}, expected 60"
        )
        async with db.pool.connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    SELECT info ->> 'referral_id' AS delivery_id, count(*) AS deliveries
                      FROM app.billing_logs
                     WHERE user_id = %s
                       AND info ->> 'source' = 'referral'
                       AND info ->> 'referral_id' IN (%s, %s)
                     GROUP BY info ->> 'referral_id'
                    """,
                    (user_id, delivery_a, delivery_b),
                )
                counts = {
                    row["delivery_id"]: row["deliveries"]
                    for row in await cur.fetchall()
                }
        assert counts == {delivery_a: 1, delivery_b: 1}

        # Count concurrent deliveries of the same period only once.
        period_c_end = moment + timedelta(days=5)
        period_c_step = "hk13_databas_period_c"
        legacy_offset = timezone(timedelta(hours=2))
        support = membership_grant_service.membership_support_repo
        real_log = support.insert_billing_log

        async def insert_original_legacy_period(**kwargs):
            if kwargs["step"] == period_c_step:
                kwargs = {
                    **kwargs,
                    "info": {
                        **kwargs["info"],
                        "effective_at": moment.astimezone(legacy_offset).isoformat(),
                        "expires_at": period_c_end.astimezone(legacy_offset).isoformat(),
                    },
                }
            await real_log(**kwargs)

        monkeypatch.setattr(support, "insert_billing_log", insert_original_legacy_period)
        await asyncio.gather(
            *(
                membership_grant_service.grant_non_purchase_membership(
                    user_id=user_id,
                    source="referral",
                    effective_at=moment,
                    expires_at=period_c_end,
                    audit_step=period_c_step,
                )
                for _ in range(2)
            )
        )
        monkeypatch.setattr(support, "insert_billing_log", real_log)
        membership = await memberships_repo.get_membership(user_id)
        assert membership is not None
        assert membership["expires_at"] == moment + timedelta(days=65)

        # Keep the older UTC offset format of the original log.
        async with db.pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT info ->> 'effective_at', info ->> 'expires_at'
                      FROM app.billing_logs
                     WHERE user_id = %s AND step = %s
                    """,
                    (user_id, period_c_step),
                )
                original_period_rows = await cur.fetchall()
                assert len(original_period_rows) == 1, (
                    'concurrent period C deliveries produced duplicate log entries'
                )
                assert original_period_rows[0] == (
                    moment.astimezone(legacy_offset).isoformat(),
                    period_c_end.astimezone(legacy_offset).isoformat(),
                )

        period_c_replay_step = "hk13_databas_period_c_aterlevererad_i_utc"
        await membership_grant_service.grant_non_purchase_membership(
            user_id=user_id,
            source="referral",
            effective_at=moment,
            expires_at=period_c_end,
            audit_step=period_c_replay_step,
        )
        membership = await memberships_repo.get_membership(user_id)
        assert membership is not None
        assert membership["expires_at"] == moment + timedelta(days=65)
        async with db.pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT count(*)
                      FROM app.billing_logs
                     WHERE user_id = %s AND step IN (%s, %s)
                    """,
                    (user_id, period_c_step, period_c_replay_step),
                )
                assert (await cur.fetchone())[0] == 1
    finally:
        await _delete_test_user(user_id)


async def test_databas_sparoperatorens_fasta_period_flyttas_inte(async_client, monkeypatch):
    """Preserve the operator-defined period through the actual caller."""
    registration = await register_user(async_client)
    user_id = str(registration[1])
    del registration
    approved_start = datetime.now(timezone.utc) - timedelta(minutes=5)

    class AuthorityClock(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return approved_start.replace(tzinfo=None)
            return approved_start.astimezone(tz)

    monkeypatch.setattr(e2e_trace_service, "datetime", AuthorityClock)
    monkeypatch.setattr(
        membership_grant_service,
        "_utc_now",
        lambda: approved_start + timedelta(minutes=5),
        raising=False,
    )
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", AsyncMock())
    try:
        await e2e_trace_service._grant_trace_membership(
            trace_run_id=str(uuid4()),
            trace_key="hk13_fast_operatorperiod",
            trace_owner="hk13_lokalt_databasprov",
            synthetic_user_id=user_id,
        )
        membership = await memberships_repo.get_membership(user_id)
        assert membership is not None
        assert membership["effective_at"] == approved_start
        assert membership["expires_at"] == approved_start + e2e_trace_service._TRACE_MEMBERSHIP_DURATION
    finally:
        await _delete_test_user(user_id)
