
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from app.repositories import memberships as memberships_repo
from app.services import membership_grant_service
from app.services import special_offer_acquisition_checkout_service as offer_checkout
from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")

# Use synthetic identifiers and offset dates for the ordering test.
USER_ID = "00000000-0000-0000-0000-000000000042"
ARSPRENUMERATIONEN = "sub_test_annual_membership"
PAKETET = "sub_test_package_membership"
ARETS_SLUT = datetime(2027, 7, 25, 7, 37, tzinfo=timezone.utc)
PAKETMANADENS_SLUT = datetime(2026, 9, 25, 8, 25, 6, tzinfo=timezone.utc)


class _Cursor:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row
        self.queries: list[str] = []

    async def __aenter__(self) -> "_Cursor":
        return self

    async def __aexit__(self, *_exc: Any) -> bool:
        return False

    async def execute(self, sql: str, params: Any = None) -> None:
        self.queries.append(str(sql))

    async def fetchone(self) -> dict[str, Any]:
        return self.row


class _Conn:
    """Return the same row for every query on this minimal connection."""

    def __init__(self, row: dict[str, Any]) -> None:
        self._row = row
        self.cursors: list[_Cursor] = []

    def cursor(self, row_factory: Any = None) -> _Cursor:
        cursor = _Cursor(self._row)
        self.cursors.append(cursor)
        return cursor

    def queries(self) -> list[str]:
        return [q for c in self.cursors for q in c.queries]


def _befintlig_rad(**overrides: Any) -> dict[str, Any]:
    row = {
        "membership_id": "00000000-0000-0000-0000-0000000000aa",
        "user_id": USER_ID,
        "status": "active",
        "effective_at": datetime(2026, 7, 25, 7, 37, tzinfo=timezone.utc),
        "expires_at": ARETS_SLUT,
        "canceled_at": None,
        "ended_at": None,
        "source": "purchase",
        "provider": "stripe",
        "provider_customer_id": "cus_test_membership_guard",
        "provider_subscription_id": ARSPRENUMERATIONEN,
        "created_at": None,
        "updated_at": None,
    }
    row.update(overrides)
    return row


def _skrev_medlemsraden(conn: _Conn) -> bool:
    return any("INSERT INTO app.memberships" in q for q in conn.queries())


def _skrev_billing_log(conn: _Conn) -> bool:
    return any("app.billing_logs" in q for q in conn.queries())


# Exercise the first and third cases.

async def test_kortare_period_skriver_inte_over_en_langre() -> None:
    conn = _Conn(_befintlig_rad())

    resultat = await memberships_repo.upsert_membership_record(
        USER_ID,
        status="canceled",
        expires_at=PAKETMANADENS_SLUT,
        canceled_at=datetime(2026, 8, 29, 6, 39, 27, tzinfo=timezone.utc),
        ended_at=datetime(2026, 8, 29, 6, 39, 27, tzinfo=timezone.utc),
        provider_subscription_id=PAKETET,
        conn=conn,
    )

    assert not _skrev_medlemsraden(conn), 'the existing row must remain unchanged'
    assert _skrev_billing_log(conn), 'the refusal must remain auditable'
    assert resultat["expires_at"] == ARETS_SLUT
    assert resultat["provider_subscription_id"] == ARSPRENUMERATIONEN


def test_agarskapsregeln_namnger_kollisionen() -> None:
    """Distinguish a shorter period on the current subscription from one on another subscription."""
    reason = memberships_repo._membership_downgrade_reason(
        _befintlig_rad(),
        {
            "status": "canceled",
            "expires_at": PAKETMANADENS_SLUT,
            "provider_subscription_id": PAKETET,
            "source": "purchase",
        },
        now=datetime(2026, 8, 29, 6, 39, 27, tzinfo=timezone.utc),
    )
    assert reason == "shorter_expiry_other_subscription"


def test_expired_med_oforandrad_period_ar_ocksa_en_nedgradering() -> None:
    """Check that a status downgrade cannot bypass the period guard by keeping the same dates."""
    reason = memberships_repo._membership_downgrade_reason(
        _befintlig_rad(expires_at=PAKETMANADENS_SLUT, provider_subscription_id=PAKETET),
        {
            "status": "expired",
            "expires_at": PAKETMANADENS_SLUT,
            "provider_subscription_id": PAKETET,
            "source": "purchase",
        },
        now=datetime(2026, 8, 29, 6, 39, 27, tzinfo=timezone.utc),
    )
    assert reason == "status_leaves_active_set"


# --------------------------------------------------------------- 2

async def test_aterbetalningen_far_sanka_raden() -> None:
    """Permit the three authorized paths to shorten a membership."""
    conn = _Conn(_befintlig_rad())
    now = datetime.now(timezone.utc)

    await memberships_repo.upsert_membership_record(
        USER_ID,
        allow_downgrade=True,
        status="expired",
        expires_at=now,
        canceled_at=now,
        ended_at=now,
        conn=conn,
    )

    assert _skrev_medlemsraden(conn), 'a refund must update the row'
    assert not _skrev_billing_log(conn), 'no refusal should be logged'


async def test_betalvagen_vidarebefordrar_flaggan(monkeypatch) -> None:
    """Propagate the refund flag through the service to the repository."""
    sedda: list[Any] = []

    async def fake_get_membership(*_a: Any, **_k: Any) -> dict[str, Any]:
        return _befintlig_rad()

    async def fake_upsert(_user_id: str, **kwargs: Any) -> dict[str, Any]:
        sedda.append(kwargs.get("allow_downgrade"))
        return _befintlig_rad()

    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership", fake_get_membership
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo, "upsert_membership_record", fake_upsert
    )
    monkeypatch.setattr(
        subscription_service, "sync_onboarding_state", lambda *_a, **_k: _noop()
    )

    now = datetime.now(timezone.utc)
    await subscription_service._write_payment_membership_state(
        USER_ID,
        status="expired",
        effective_at=None,
        expires_at=now,
        canceled_at=now,
        ended_at=now,
        allow_downgrade=True,
    )
    await subscription_service._write_payment_membership_state(
        USER_ID,
        status="active",
        effective_at=None,
        expires_at=now,
        canceled_at=None,
        ended_at=None,
    )

    assert sedda == [True, False]


async def _noop() -> None:
    return None


# --------------------------------------------------------------- 4

async def test_andra_medlemskapskopet_nekas_pa_svenska(monkeypatch) -> None:
    """Report the current entitlement and its end date in the error message."""

    async def fake_get_membership(*_a: Any, **_k: Any) -> dict[str, Any]:
        return _befintlig_rad()

    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership", fake_get_membership
    )

    with pytest.raises(subscription_service.SubscriptionError) as exc:
        await subscription_service._require_no_active_membership_subscription(
            USER_ID
        )

    assert exc.value.status_code == 409
    assert "25 juli 2027" in exc.value.detail
    assert "medlemskapsprenumeration" in exc.value.detail


async def test_utan_medlemskap_slapper_kassan_igenom(monkeypatch) -> None:
    async def fake_get_membership(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership", fake_get_membership
    )
    await subscription_service._require_no_active_membership_subscription("u1")


# --------------------------------------------------------------- 5

def test_paketet_nekas_inte_och_skjuter_inte_langre_upp_i_kassan() -> None:
    assert not hasattr(offer_checkout, "_existing_membership_ends_at")
    assert not hasattr(offer_checkout, "_acquisition_subscription_data")
    assert not hasattr(offer_checkout, "SPECIAL_OFFER_ACQUISITION_TRIAL_DAYS")
    assert offer_checkout.SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS == 30
    source = Path(offer_checkout.__file__).read_text(encoding="utf-8")
    assert 'mode="payment"' in source
    assert 'mode="subscription"' not in source
    assert "trial_period_days" not in source
    assert "trial_end" not in source
    assert "subscription_data" not in source


# --------------------------------------------------------------- 6

async def test_gava_till_betalande_medlem_skjuter_fram_dragningen(monkeypatch) -> None:
    """Prevent charging for access that was just granted."""
    gavans_slut = datetime.now(timezone.utc) + timedelta(days=365)
    andrade: dict[str, Any] = {}
    loggat: list[str] = []

    async def fake_get_membership(*_a: Any, **_k: Any) -> dict[str, Any]:
        return _befintlig_rad(expires_at=datetime.now(timezone.utc) + timedelta(days=20))

    class _Ctx:
        secret_key = "sk_test_inte_en_riktig_nyckel"
        secret_source = 'synthetic_fixture'
        mode = subscription_service.stripe_mode.StripeMode.test

    async def fake_log(**kwargs: Any) -> None:
        loggat.append(str(kwargs.get("step")))

    def fake_modify(subscription_id: str, **kwargs: Any) -> dict[str, Any]:
        andrade["id"] = subscription_id
        andrade.update(kwargs)
        return {"id": subscription_id}

    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership", fake_get_membership
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode, "resolve_stripe_context", lambda: _Ctx()
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo, "insert_billing_log", fake_log
    )
    monkeypatch.setattr(subscription_service.stripe.Subscription, "modify", fake_modify)

    resultat = await subscription_service.defer_membership_billing_until(
        USER_ID, gavans_slut
    )

    assert resultat == ARSPRENUMERATIONEN
    assert andrade["id"] == ARSPRENUMERATIONEN
    assert andrade["trial_end"] == int(gavans_slut.timestamp())
    assert loggat == ["membership_billing_deferred"]


async def test_gava_kortare_an_befintlig_tid_ror_ingenting(monkeypatch) -> None:
    async def fake_get_membership(*_a: Any, **_k: Any) -> dict[str, Any]:
        return _befintlig_rad()

    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership", fake_get_membership
    )
    assert await subscription_service.defer_membership_billing_until(
        USER_ID,
        datetime.now(timezone.utc) + timedelta(days=1),
    ) is None


async def test_kortare_gava_ror_inte_stripedragningen(monkeypatch) -> None:
    gavans_slut = datetime.now(timezone.utc) + timedelta(days=1)
    oforandrad = _befintlig_rad()
    modifierat: list[dict[str, Any]] = []

    async def fake_upsert(*_a: Any, **_k: Any) -> dict[str, Any]:
        # The silent guard returns the existing row without writing.
        return dict(oforandrad)

    async def fake_get_membership(*_a: Any, **_k: Any) -> dict[str, Any]:
        return dict(oforandrad)

    async def fake_log(**_k: Any) -> None:
        return None

    async def fake_sync(*_a: Any, **_k: Any) -> None:
        return None

    class _Ctx:
        secret_key = "sk_test_inte_en_riktig_nyckel"
        secret_source = 'synthetic_fixture'
        mode = subscription_service.stripe_mode.StripeMode.test

    def fake_modify(subscription_id: str, **kwargs: Any) -> dict[str, Any]:
        modifierat.append({"id": subscription_id, **kwargs})
        return {"id": subscription_id}

    monkeypatch.setattr(memberships_repo, "upsert_membership_record", fake_upsert)
    monkeypatch.setattr(memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(
        membership_grant_service.membership_support_repo, "insert_billing_log", fake_log
    )
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", fake_sync)
    monkeypatch.setattr(
        subscription_service.membership_support_repo, "insert_billing_log", fake_log
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode, "resolve_stripe_context", lambda: _Ctx()
    )
    monkeypatch.setattr(subscription_service.stripe.Subscription, "modify", fake_modify)

    await membership_grant_service.grant_non_purchase_membership(
        user_id=USER_ID,
        source="coupon",
        effective_at=datetime.now(timezone.utc),
        expires_at=gavans_slut,
        audit_step="hk6_kortare_gava",
    )

    assert modifierat == [], (
        f'a short gift moved the existing charge to an earlier date: {modifierat}'
    )


async def test_langre_gava_flyttar_dragningen_genom_gavovagen(monkeypatch) -> None:
    """Verify that the inverse transition remains allowed."""
    gavans_slut = datetime.now(timezone.utc) + timedelta(days=365)
    fore_gavan = _befintlig_rad(
        expires_at=datetime.now(timezone.utc) + timedelta(days=20)
    )
    efter_gavan = _befintlig_rad(expires_at=gavans_slut)
    modifierat: list[dict[str, Any]] = []

    async def fake_upsert(*_a: Any, **_k: Any) -> dict[str, Any]:
        return dict(efter_gavan)

    async def fake_get_membership(*_a: Any, **_k: Any) -> dict[str, Any]:
        return dict(fore_gavan)

    async def fake_log(**_k: Any) -> None:
        return None

    async def fake_sync(*_a: Any, **_k: Any) -> None:
        return None

    class _Ctx:
        secret_key = "sk_test_inte_en_riktig_nyckel"
        secret_source = 'synthetic_fixture'
        mode = subscription_service.stripe_mode.StripeMode.test

    def fake_modify(subscription_id: str, **kwargs: Any) -> dict[str, Any]:
        modifierat.append({"id": subscription_id, **kwargs})
        return {"id": subscription_id}

    monkeypatch.setattr(memberships_repo, "upsert_membership_record", fake_upsert)
    monkeypatch.setattr(memberships_repo, "get_membership", fake_get_membership)
    monkeypatch.setattr(
        membership_grant_service.membership_support_repo, "insert_billing_log", fake_log
    )
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", fake_sync)
    monkeypatch.setattr(
        subscription_service.membership_support_repo, "insert_billing_log", fake_log
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode, "resolve_stripe_context", lambda: _Ctx()
    )
    monkeypatch.setattr(subscription_service.stripe.Subscription, "modify", fake_modify)

    await membership_grant_service.grant_non_purchase_membership(
        user_id=USER_ID,
        source="coupon",
        effective_at=datetime.now(timezone.utc),
        expires_at=gavans_slut,
        audit_step="hk6_langre_gava",
    )

    assert len(modifierat) == 1
    assert modifierat[0]["id"] == ARSPRENUMERATIONEN
    assert modifierat[0]["trial_end"] == int(gavans_slut.timestamp())
