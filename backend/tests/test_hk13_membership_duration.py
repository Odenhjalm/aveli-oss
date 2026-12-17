"""Isolate storage while testing gift accumulation and existing behavior."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.repositories import memberships as memberships_repo
from app.services import membership_grant_service, subscription_service

NOW = datetime(2026, 9, 7, tzinfo=timezone.utc)


class GiftHarness:
    def __init__(self, monkeypatch, remaining=20, *, subscription=False, provider=None):
        self.row = {
            "membership_id": "hk13-medlemsrad", "user_id": "hk13-konto",
            "source": "purchase" if subscription else "referral", "status": "active",
            "effective_at": NOW - timedelta(days=10),
            "expires_at": NOW + timedelta(days=remaining),
            "provider": provider or ("stripe" if subscription else None),
            "provider_subscription_id": "sub_hk13_fixture" if subscription else None,
            "canceled_at": None, "ended_at": None,
        }
        self.writes = []
        self.events = []
        self.charges = []
        self.logs = []
        self.fail_provider = False
        self.conn = object()
        monkeypatch.setattr(memberships_repo, "get_membership", self.read)
        monkeypatch.setattr(memberships_repo, "get_membership_for_update", self.read)
        monkeypatch.setattr(memberships_repo, "upsert_membership_record", self.write)
        support = membership_grant_service.membership_support_repo
        monkeypatch.setattr(support, "insert_billing_log", self.log)
        monkeypatch.setattr(support, "membership_grant_transaction", self.transaction, raising=False)
        monkeypatch.setattr(support, "has_membership_grant", self.has_grant, raising=False)
        monkeypatch.setattr(membership_grant_service, "_utc_now", lambda: NOW, raising=False)
        monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", self.sync)
        monkeypatch.setattr(subscription_service, "run_in_threadpool", self.in_thread)
        monkeypatch.setattr(subscription_service.stripe_mode, "resolve_stripe_context",
                            lambda: subscription_service.stripe_mode.StripeContext(
                                secret_key='sk_test_hk13_fixture',secret_source='synthetic_fixture',
                                mode=subscription_service.stripe_mode.StripeMode.test))
        monkeypatch.setattr(subscription_service.stripe.Subscription, "modify", self.move_charge)

    @asynccontextmanager
    async def transaction(self, _user_id):
        yield self.conn
        self.events.append("commit")

    async def read(self, *_args, **_kwargs):
        return dict(self.row)

    async def write(self, _user_id, **values):
        self.events.append("skrivning")
        self.writes.append(dict(values))
        candidate = {**self.row, **values}
        if memberships_repo._membership_downgrade_reason(self.row, candidate, now=NOW) is None:
            self.row.update({k: v for k, v in values.items() if k != "conn"})
        return dict(self.row)

    async def log(self, **values):
        self.logs.append(values)

    async def has_grant(self, *, user_id, source, identity, conn):
        return any(
            row.get("user_id") == user_id
            and row.get("info", {}).get("source") == source
            and all(row.get("info", {}).get(k) == v for k, v in identity.items())
            for row in self.logs
        )

    async def sync(self, *_args, **_kwargs):
        return None

    async def in_thread(self, action):
        return action()

    def move_charge(self, subscription_id, **values):
        self.events.append("framflyttning")
        if self.fail_provider:
            raise RuntimeError('simulated provider failure')
        self.charges.append({"id": subscription_id, **values})
        return {"id": subscription_id}

    async def deliver(self, delivery="A", days=30, *, audit_step="hk13_gava"):
        return await membership_grant_service.grant_non_purchase_membership(
            user_id="hk13-konto", source="referral", effective_at=NOW,
            expires_at=NOW + timedelta(days=days), audit_step=audit_step,
            audit_info={"referral_id": delivery},
        )


async def test_tjugo_plus_trettio_ger_femtio(monkeypatch):
    """Combine 20 remaining days and a 30-day gift into 50 days across daylight saving changes."""
    gift = GiftHarness(monkeypatch, 20)
    # Calculate credit days in UTC even if psycopg returns a local time zone.
    gift.row["expires_at"] = gift.row["expires_at"].astimezone(ZoneInfo("Europe/Stockholm"))
    result = await gift.deliver()
    assert result["expires_at"] == NOW + timedelta(days=50)
    assert gift.charges == []


async def test_fyrtio_plus_trettio_ger_sjuttio(monkeypatch):
    """Count a shorter additional gift in full."""
    gift = GiftHarness(monkeypatch, 40)
    result = await gift.deliver()
    assert result["expires_at"] == NOW + timedelta(days=70)
    assert gift.charges == []


async def test_prenumeration_flyttar_dragningen_utan_additiv_tid(monkeypatch):
    """Preserve the existing subscriber renewal adjustment without adding time twice."""
    gift = GiftHarness(monkeypatch, subscription=True)
    result = await gift.deliver()
    gift_end = NOW + timedelta(days=30)
    assert len(gift.charges) == 1
    assert gift.charges[0]["trial_end"] == int(gift_end.timestamp())
    assert result["expires_at"] == gift_end
    assert len(gift.writes) == 1
    assert gift.writes[0]["expires_at"] == gift_end
    assert gift.events.index("skrivning") < gift.events.index("framflyttning")
    gift.fail_provider = True
    retained = await gift.deliver("B", 60)
    assert retained["expires_at"] == NOW + timedelta(days=60)
    assert len(gift.charges) == 1
    assert len(gift.writes) == 2


async def test_samma_leverans_staplas_en_gang(monkeypatch):
    """Credit each gift once when the first of two gifts is replayed."""
    gift = GiftHarness(monkeypatch, 20)
    await gift.deliver("A", 30)
    await gift.deliver("B", 10)
    result = await gift.deliver("A", 30, audit_step="hk13_aterleverans")
    assert result["expires_at"] == NOW + timedelta(days=60)
    assert len(gift.writes) == 2
    assert gift.charges == []


@pytest.mark.parametrize("provider", ["apple_iap", "google_play_billing"])
async def test_native_prenumeration_far_additiv_tid(monkeypatch, provider):
    """Prevent native account identities from selecting a Stripe extension."""
    gift = GiftHarness(monkeypatch, subscription=True, provider=provider)
    result = await gift.deliver()
    assert result["expires_at"] == NOW + timedelta(days=50)
    assert gift.charges == []


@pytest.mark.parametrize("status", ["canceled", "expired"])
async def test_avslutad_prenumeration_forblir_additiv_vid_nasta_gava(monkeypatch, status):
    """Keep cancelled billing inactive after two gifts."""
    gift = GiftHarness(monkeypatch, subscription=True)
    gift.row["status"] = status
    gift.row["canceled_at"] = NOW - timedelta(days=1)
    if status == "expired":
        gift.row["ended_at"] = NOW - timedelta(days=1)
    await gift.deliver("A", 30)
    result = await gift.deliver("B", 10)
    assert result["expires_at"] == NOW + timedelta(days=60)
    assert gift.charges == []


async def test_kortare_gava_flyttar_inte_prenumerantens_dragning(monkeypatch):
    """A shorter gift must never move a scheduled charge earlier."""
    gift = GiftHarness(monkeypatch, 40, subscription=True)
    result = await gift.deliver()
    assert result["expires_at"] == NOW + timedelta(days=40)
    assert gift.charges == []


def test_nedgraderingssparren_vagrar_fortfarande_kortare_slut():
    """Preserve the guard against shortening the current entitlement."""
    before = {"status": "active", "expires_at": NOW + timedelta(days=40)}
    incoming = {"status": "active", "expires_at": NOW + timedelta(days=30)}
    assert memberships_repo._membership_downgrade_reason(before, incoming, now=NOW) == "shorter_expiry"
