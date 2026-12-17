
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

import pytest
from psycopg.rows import dict_row

from app import db as app_db
from app.repositories import marketing_consent
from app.repositories import memberships as memberships_repo

from .utils import auth_header, ensure_admin_user, register_auth_user

pytestmark = pytest.mark.anyio("asyncio")


# Choose a year unused by tests that record the current timestamp.
FORSTA_DAGEN = "2019-03-01"
ANDRA_DAGEN = "2019-03-02"
SEDAN = datetime(2019, 1, 1, tzinfo=timezone.utc)

# Isolate the time boundary in a separate pair of days.
GRANS_UTC_DAG = "2019-05-17"
GRANS_SVENSK_DAG = "2019-05-18"
GRANSFALLET = datetime(2019, 5, 17, 23, 30, tzinfo=timezone.utc)

_UUID_MONSTER = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def _tid(dag: str, timme: int, minut: int = 0) -> datetime:
    ar, manad, dagen = (int(del_) for del_ in dag.split("-"))
    return datetime(ar, manad, dagen, timme, minut, tzinfo=timezone.utc)


async def _rakning_per_dag() -> dict[str, dict[str, int]]:
    rader = await marketing_consent.daily_decision_counts(since=SEDAN)
    return {str(rad["day"]): {k: int(v) for k, v in rad.items() if k != "day"} for rad in rader}


def _skillnad(fore: dict[str, dict[str, int]], efter: dict[str, dict[str, int]], dag: str) -> dict[str, int]:
    f = fore.get(dag, {})
    e = efter.get(dag, {})
    return {nyckel: e.get(nyckel, 0) - f.get(nyckel, 0) for nyckel in e or f}


async def _rader_i_boken() -> int:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("select count(*) from app.marketing_consent_decisions")
            rad = await cur.fetchone()
    return int(rad[0])


async def _nytt_subjekt(async_client) -> str:
    konto = await register_auth_user(
        async_client,
        email=f"a3_{uuid.uuid4().hex[:8]}@example.invalid",
        password="Secret123!",
        display_name="A3 Consent Counter",
    )
    return konto["user_id"]


async def _slapp_in_i_appen(async_client, konto: dict[str, str]) -> None:
    """Require app entry before checking administrator access."""
    skapa = await async_client.post(
        "/auth/onboarding/create-profile",
        headers=auth_header(konto["access_token"]),
        json={"display_name": "A3 Consent Counter"},
    )
    assert skapa.status_code == 200, skapa.text
    klar = await async_client.post(
        "/auth/onboarding/complete",
        headers=auth_header(konto["access_token"]),
    )
    assert klar.status_code == 200, klar.text
    await memberships_repo.upsert_membership_record(
        konto["user_id"], status="active", source="coupon"
    )


async def test_besluten_raknas_per_dygn_och_per_svar(async_client) -> None:
    a = await _nytt_subjekt(async_client)
    b = await _nytt_subjekt(async_client)

    fore = await _rakning_per_dag()

    for subjekt, val, nar in (
        (a, "granted", _tid(FORSTA_DAGEN, 10)),
        (a, "declined", _tid(FORSTA_DAGEN, 12)),
        (b, "granted", _tid(FORSTA_DAGEN, 18)),
        (a, "granted", _tid(ANDRA_DAGEN, 9)),
    ):
        assert await marketing_consent.record_decision(
            user_id=subjekt, choice=val, consent_version=2, decided_at=nar
        )

    efter = await _rakning_per_dag()

    assert _skillnad(fore, efter, FORSTA_DAGEN) == {
        "decisions": 3,
        "granted": 2,
        "declined": 1,
        "subjects": 2,
    }
    assert _skillnad(fore, efter, ANDRA_DAGEN) == {
        "decisions": 1,
        "granted": 1,
        "declined": 0,
        "subjects": 1,
    }


async def test_aggregeringen_skriver_ingenting(async_client) -> None:
    """Verify that reading the ledger never changes its contents."""
    subjekt = await _nytt_subjekt(async_client)
    assert await marketing_consent.record_decision(
        user_id=subjekt, choice="granted", consent_version=2, decided_at=_tid(FORSTA_DAGEN, 8)
    )

    fore = await _rader_i_boken()
    await marketing_consent.daily_decision_counts(since=SEDAN)
    await marketing_consent.grant_rate(since=SEDAN)
    assert await _rader_i_boken() == fore


async def test_dygnet_ar_utc_dygnet_aven_nar_sessionens_klocka_ar_svensk(
    async_client,
) -> None:
    subjekt = await _nytt_subjekt(async_client)
    assert await marketing_consent.record_decision(
        user_id=subjekt, choice="granted", consent_version=2, decided_at=GRANSFALLET
    )

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        # Roll back the time zone setting before returning the connection to the pool.
        async with conn.transaction(force_rollback=True):  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute("set local TimeZone = 'Europe/Stockholm'")

                await cur.execute(
                    """
                    select current_setting('TimeZone') as zon,
                           %s::timestamptz::date::text as rivalens_dygn,
                           (%s::timestamptz at time zone 'UTC')::date::text as utc_dygn
                    """,
                    (GRANSFALLET, GRANSFALLET),
                )
                prov = await cur.fetchone()
                assert prov is not None
                assert prov["zon"] == "Europe/Stockholm"
                assert prov["utc_dygn"] == GRANS_UTC_DAG
                assert prov["rivalens_dygn"] == GRANS_SVENSK_DAG, (
                    'local and UTC rounding agree, so the fixture cannot distinguish time zones'
                )

                await cur.execute(
                    marketing_consent.DAILY_DECISION_COUNTS_SQL, (GRANSFALLET,)
                )
                rader = {str(rad["day"]): rad for rad in await cur.fetchall()}

                await cur.execute(marketing_consent.GRANT_RATE_SQL, (GRANSFALLET,))
                grant_rader = {str(rad["dag"]) for rad in await cur.fetchall()}

    assert GRANS_UTC_DAG in rader, (
        'the UTC decision was assigned to the wrong date'
    )
    assert GRANS_SVENSK_DAG not in rader, (
        'the decision used the local Swedish date instead of the UTC date'
    )
    assert GRANS_UTC_DAG in grant_rader
    assert GRANS_SVENSK_DAG not in grant_rader, (
        'grant_rate still uses the session time zone'
    )


async def test_lasvagen_lamnar_inte_ut_nagot_subjekt(async_client) -> None:
    """Exclude account IDs, their hashes and UUID-shaped values."""
    larande = await register_auth_user(
        async_client,
        email=f"a3_sub_{uuid.uuid4().hex[:8]}@example.invalid",
        password="Secret123!",
        display_name="A3 Learner",
    )
    beslut = await async_client.post(
        "/api/marketing/consent-decision",
        headers=auth_header(larande["access_token"]),
        json={"choice": "declined", "consent_version": 2},
    )
    assert beslut.status_code == 202, beslut.text
    assert beslut.json()["status"] == "recorded"

    admin = await ensure_admin_user(async_client)
    await _slapp_in_i_appen(async_client, admin)

    svar = await async_client.get(
        "/admin/marketing/consent-ledger-summary",
        headers=auth_header(admin["access_token"]),
    )
    assert svar.status_code == 200, svar.text

    rått = svar.text
    assert larande["user_id"] not in rått
    assert admin["user_id"] not in rått
    assert larande["email"] not in rått
    assert _UUID_MONSTER.search(rått) is None, (
        f'UUID-shaped value returned by the query: {_UUID_MONSTER.search(rått).group(0)}'  # type: ignore[union-attr]
    )

    kropp: dict[str, Any] = json.loads(rått)
    assert set(kropp) == {
        "ledger",
        "population",
        "population_note",
        "since",
        "days",
        "totals",
    }
    assert kropp["ledger"] == "app.marketing_consent_decisions"
    assert kropp["population"] == "authenticated_accounts_including_migrated_refusals"
    for dag in kropp["days"]:
        assert set(dag) == {"day", "decisions", "granted", "declined", "subjects"}
        assert all(isinstance(dag[n], int) for n in ("decisions", "granted", "declined", "subjects"))
    assert set(kropp["totals"]) == {"decisions", "granted", "declined"}


async def test_svaret_sager_vilken_population_talen_beskriver(async_client) -> None:
    """Distinguish consent counts from advertising traffic."""
    admin = await ensure_admin_user(async_client)
    await _slapp_in_i_appen(async_client, admin)

    svar = await async_client.get(
        "/admin/marketing/consent-ledger-summary",
        headers=auth_header(admin["access_token"]),
    )
    assert svar.status_code == 200, svar.text
    notis = svar.json()["population_note"]
    assert "INLOGGADE MEDLEMMAR" in notis
    assert "INTE annonstrafik" in notis
    assert "ankomsträknarens" in notis


async def test_lasvagen_ar_stangd_for_den_som_inte_ar_admin(async_client) -> None:
    utan_session = await async_client.get("/admin/marketing/consent-ledger-summary")
    assert utan_session.status_code in (401, 403), utan_session.text

    larande = await register_auth_user(
        async_client,
        email=f"a3_nekad_{uuid.uuid4().hex[:8]}@example.invalid",
        password="Secret123!",
        display_name="A3 Not Admin",
    )
    await _slapp_in_i_appen(async_client, larande)
    nekad = await async_client.get(
        "/admin/marketing/consent-ledger-summary",
        headers=auth_header(larande["access_token"]),
    )
    assert nekad.status_code == 403, nekad.text


async def test_fonstret_har_ett_tak(async_client) -> None:
    admin = await ensure_admin_user(async_client)
    await _slapp_in_i_appen(async_client, admin)
    huvud = auth_header(admin["access_token"])

    for otillaten in (0, -1, 366):
        svar = await async_client.get(
            "/admin/marketing/consent-ledger-summary",
            params={"days": otillaten},
            headers=huvud,
        )
        assert svar.status_code == 422, (otillaten, svar.text)

    godtagen = await async_client.get(
        "/admin/marketing/consent-ledger-summary",
        params={"days": 365},
        headers=huvud,
    )
    assert godtagen.status_code == 200, godtagen.text
