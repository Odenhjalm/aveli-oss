
from __future__ import annotations

import uuid
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app import db as app_db


pytestmark = pytest.mark.anyio


async def _register(async_client) -> tuple[dict[str, str], str]:
    """Create an account and return its authentication headers and user ID."""
    email = f"mkt02_{uuid.uuid4().hex[:8]}@example.invalid"
    response = await async_client.post(
        "/auth/register", json={"email": email, "password": "Secret123!"}
    )
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select user_id::text from app.auth_subjects where email = %s",
                (email.lower(),),
            )
            row = await cur.fetchone()
    assert row is not None, f"no auth subject for {email}"
    return headers, str(row[0])


async def _rows(user_id: str) -> list[dict[str, Any]]:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select choice, consent_version, decided_at
                  from app.marketing_consent_decisions
                 where user_id = %s::uuid
                 order by id asc
                """,
                (user_id,),
            )
            return [
                {"choice": r[0], "consent_version": r[1], "decided_at": r[2]}
                for r in await cur.fetchall()
            ]


async def test_requires_authentication(async_client):
    response = await async_client.post(
        "/api/marketing/consent-decision",
        json={"choice": "granted", "consent_version": 2},
    )
    assert response.status_code in (401, 403), response.text


async def test_a_granted_decision_reaches_the_database(async_client):
    headers, user_id = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/consent-decision",
        json={"choice": "granted", "consent_version": 2},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "recorded"}
    rows = await _rows(user_id)
    assert [row["choice"] for row in rows] == ["granted"]
    assert rows[0]["consent_version"] == 2


async def test_a_declined_decision_is_recorded_too(async_client):
    headers, user_id = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/consent-decision",
        json={"choice": "declined", "consent_version": 2},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "recorded"}
    assert [row["choice"] for row in await _rows(user_id)] == ["declined"]


async def test_the_ledger_keeps_every_decision_not_just_the_last(async_client):
    """Preserve three consent records for opt-in, withdrawal and renewed opt-in."""
    headers, user_id = await _register(async_client)
    for choice in ("granted", "declined", "granted"):
        response = await async_client.post(
            "/api/marketing/consent-decision",
            json={"choice": choice, "consent_version": 2},
            headers=headers,
        )
        assert response.status_code == 202, response.text
    assert [row["choice"] for row in await _rows(user_id)] == [
        "granted",
        "declined",
        "granted",
    ]


async def test_dated_retries_are_acknowledged_once_even_concurrently(async_client):
    """REGRESSION GUARD: a lost response and concurrent retries add one row."""
    headers, user_id = await _register(async_client)
    decided_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    payload = {
        "choice": "declined", "consent_version": 4,
        "expected_user_id": user_id, "decided_at": decided_at.isoformat(),
    }
    responses = await asyncio.gather(*[
        async_client.post("/api/marketing/consent-decision", json=payload, headers=headers)
        for _ in range(3)
    ])
    assert [(r.status_code, r.json()) for r in responses] == [
        (202, {"status": "recorded"})
    ] * 3
    rows = await _rows(user_id)
    assert len(rows) == 1
    assert rows[0]["decided_at"] == decided_at


async def test_old_grant_retry_cannot_replace_newer_refusal(async_client):
    """REGRESSION GUARD: an older request never revives a revoked grant."""
    headers, user_id = await _register(async_client)
    now = datetime.now(timezone.utc)
    for choice, when in [
        ("granted", now - timedelta(minutes=3)),
        ("declined", now - timedelta(minutes=1)),
        ("granted", now - timedelta(minutes=3)),
    ]:
        response = await async_client.post(
            "/api/marketing/consent-decision", headers=headers,
            json={"choice": choice, "consent_version": 4,
                  "expected_user_id": user_id, "decided_at": when.isoformat()},
        )
        assert response.status_code == 202, response.text
    assert [r["choice"] for r in await _rows(user_id)] == ["granted", "declined"]


async def test_queued_decision_and_cleanup_cannot_cross_accounts(async_client, monkeypatch):
    """REGRESSION GUARD: a session switch cannot target the new account."""
    headers, user_id = await _register(async_client)
    other_id = str(uuid.uuid4())
    from app.services import meta_capi_service

    async def unexpected_cleanup(*args, **kwargs):
        pytest.fail("cleanup ran against the wrong session")

    monkeypatch.setattr(meta_capi_service, "revoke_signals_for_user", unexpected_cleanup)
    response = await async_client.post(
        "/api/marketing/consent-decision", headers=headers,
        json={"choice": "declined", "consent_version": 4,
              "expected_user_id": other_id, "decided_at": datetime.now(timezone.utc).isoformat()},
    )
    assert response.status_code == 409
    assert await _rows(user_id) == []
    response = await async_client.delete(
        f"/api/marketing/conversion-signal?expected_user_id={other_id}", headers=headers,
    )
    assert response.status_code == 409


async def test_slow_client_clock_does_not_discard_a_refusal(async_client):
    """REGRESSION GUARD: a withdrawal wins even with a slow browser clock."""
    headers, user_id = await _register(async_client)
    now = datetime.now(timezone.utc)
    for choice, when in [
        ("granted", now - timedelta(minutes=1)),
        ("declined", now - timedelta(days=1)),
        ("declined", now - timedelta(days=1)),
    ]:
        response = await async_client.post(
            "/api/marketing/consent-decision", headers=headers,
            json={"choice": choice, "consent_version": 4,
                  "expected_user_id": user_id, "decided_at": when.isoformat()},
        )
        assert response.status_code == 202, response.text
    rows = await _rows(user_id)
    assert [r["choice"] for r in rows] == ["granted", "declined"]
    assert rows[-1]["decided_at"] >= now


@pytest.mark.parametrize(
    "payload",
    [
        {"choice": "kanske", "consent_version": 2},
        {"choice": "granted", "consent_version": 0},
        {"choice": "granted"},
        {"consent_version": 2},
        {"choice": "granted", "consent_version": 2, "email": "a@b.c"},
    ],
)
async def test_the_schema_refuses_what_is_not_a_decision(async_client, payload):
    """Reject unexpected fields to prevent personal data entering the payload."""
    headers, _ = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/consent-decision", json=payload, headers=headers
    )
    assert response.status_code == 422, response.text


async def test_the_ledger_is_append_only_in_the_database(async_client):
    """Enforce the rule in the database."""
    import psycopg

    headers, user_id = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/consent-decision",
        json={"choice": "granted", "consent_version": 2},
        headers=headers,
    )
    assert response.status_code == 202, response.text

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            with pytest.raises(psycopg.errors.RaiseException):
                await cur.execute(
                    """
                    update app.marketing_consent_decisions
                       set choice = 'declined'
                     where user_id = %s::uuid
                    """,
                    (user_id,),
                )
        await conn.rollback()
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            with pytest.raises(psycopg.errors.RaiseException):
                await cur.execute(
                    "delete from app.marketing_consent_decisions "
                    "where user_id = %s::uuid",
                    (user_id,),
                )
        await conn.rollback()

    assert [row["choice"] for row in await _rows(user_id)] == ["granted"]


async def test_the_governed_deletion_context_is_the_one_way_out(async_client):
    """Restrict erasure to the designated deletion path."""
    headers, user_id = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/consent-decision",
        json={"choice": "declined", "consent_version": 2},
        headers=headers,
    )
    assert response.status_code == 202, response.text

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("set local app.account_deletion_context = 'on'")
            await cur.execute(
                "delete from app.marketing_consent_decisions "
                "where user_id = %s::uuid",
                (user_id,),
            )
        await conn.commit()

    assert await _rows(user_id) == []
