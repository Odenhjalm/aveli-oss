
from __future__ import annotations

import json
import hashlib
import logging
import uuid
from typing import Any

import httpx
import pytest

from app.config import settings
from app.services import meta_capi_service


pytestmark = pytest.mark.anyio

FBP = "fb.1.1757700000000.1234567890"
EVENT_ID = "c55dc050-0c08-5e33-a1dc-333213610810"


async def _register(async_client, *, email: str | None = None) -> tuple[dict[str, str], str]:
    """Creates an account and returns (auth headers, user_id)."""
    email = email or f"capi_{uuid.uuid4().hex[:6]}@example.invalid"
    response = await async_client.post(
        "/auth/register", json={"email": email, "password": "Secret123!"}
    )
    assert response.status_code == 201, response.text
    from app import db as app_db

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select user_id::text from app.auth_subjects where email = %s",
                (email,),
            )
            row = await cur.fetchone()
    assert row is not None, "no auth subject was created"
    return {"Authorization": f"Bearer {response.json()['access_token']}"}, row[0]


@pytest.fixture
def recorded_sends(monkeypatch):
    calls: list[dict[str, Any]] = []

    async def fake_report(*, event_id, signal, event_time=None, identity=None):
        calls.append(
            {"event_id": event_id, "signal": signal, "event_time": event_time, "identity": identity}
        )

    monkeypatch.setattr(
        meta_capi_service, "report_complete_registration_safely", fake_report
    )
    return calls


@pytest.fixture
def capi_enabled(monkeypatch):
    monkeypatch.setattr(settings, "meta_capi_access_token", "test-token")
    monkeypatch.setattr(settings, "meta_pixel_id", "1000000000000001")
    monkeypatch.setattr(settings, "meta_capi_min_consent_version", 2)
    from app.routes import marketing_signals

    marketing_signals._registration_seen.clear()


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "event_name": "CompleteRegistration",
        "event_id": EVENT_ID,
        "marketing_signal": {"fbp": FBP, "consent_version": 2},
    }
    body.update(overrides)
    return body


async def test_requires_authentication(async_client, capi_enabled, recorded_sends):
    response = await async_client.post("/api/marketing/conversion-signal", json=_body())
    assert response.status_code == 401, response.text
    assert recorded_sends == []


async def test_accepts_a_consented_signal_and_forwards_only_the_dp_mpi_111_keys(
    async_client, capi_enabled, recorded_sends
):
    headers, _ = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(marketing_signal={"fbp": FBP, "fbc": "fb.1.1757700000001.IwAR2abc", "consent_version": 2}),
        headers={**headers, "User-Agent": "Mozilla/5.0 (Test)"},
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "accepted"}
    assert len(recorded_sends) == 1
    sent = recorded_sends[0]
    assert sent["event_id"] == EVENT_ID
    signal = sent["signal"]
    assert signal.fbp == FBP
    assert signal.fbc == "fb.1.1757700000001.IwAR2abc"
    assert signal.client_user_agent == "Mozilla/5.0 (Test)"
    assert signal.consent_version == 2
    assert not hasattr(signal, "email") and not hasattr(signal, "user_id")
    assert sent["identity"] is None  # a v2 consent never named the account


@pytest.mark.parametrize("test_code", [None, "TEST_TRACE"])
@pytest.mark.parametrize("appendix", ["", ".Bg", ".AQYCAQAA"])
async def test_registration_reaches_graph_with_the_client_id_and_source_url(
    async_client, capi_enabled, monkeypatch, test_code, appendix
):
    """Exercise registration, auth, route, background task and CAPI together.

    Only Graph's HTTP transport is replaced; no event reaches Meta. The other
    route tests replace the reporting function and cannot prove this boundary.
    """
    requests: list[httpx.Request] = []

    def receive(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"events_received": 1})

    monkeypatch.setattr(
        meta_capi_service, "_transport_override", httpx.MockTransport(receive)
    )
    monkeypatch.setattr(settings, "frontend_base_url", "https://example.invalid")
    monkeypatch.setattr(settings, "meta_capi_graph_version", "v26.0")
    monkeypatch.setattr(settings, "meta_capi_test_event_code", test_code)
    headers, user_id = await _register(async_client)
    fbp = FBP + appendix
    fbc = "fb.1.1757700000001.IwAR2abc" + appendix
    body = _body(
        marketing_signal={"fbp": fbp, "fbc": fbc, "consent_version": 2}
    )
    request_headers = {
        **headers,
        "User-Agent": "Mozilla/5.0 (Registration chain test)",
        "X-Forwarded-For": "192.0.2.10",
    }

    first = await async_client.post(
        "/api/marketing/conversion-signal", json=body, headers=request_headers
    )
    second = await async_client.post(
        "/api/marketing/conversion-signal", json=body, headers=request_headers
    )

    assert first.status_code == second.status_code == 202
    assert first.json() == {"status": "accepted"}
    assert second.json() == {"status": "dropped"}
    assert len(requests) == 1
    assert str(requests[0].url) == (
        "https://graph.facebook.com/v26.0/1000000000000001/events"
    )
    payload = json.loads(requests[0].content)
    assert len(payload["data"]) == 1
    event = payload["data"][0]
    assert event["event_name"] == "CompleteRegistration"
    assert event["event_id"] == EVENT_ID
    assert event["action_source"] == "website"
    assert event["event_source_url"] == "https://example.invalid/#/signup"
    assert event["user_data"] == {
        "fbp": fbp,
        "fbc": fbc,
        "client_ip_address": "192.0.2.10",
        "client_user_agent": request_headers["User-Agent"],
    }
    assert user_id not in json.dumps(payload)
    if test_code is None:
        assert "test_event_code" not in payload
    else:
        assert payload["test_event_code"] == test_code


@pytest.mark.parametrize("consent_version", [3, 4])
async def test_hashed_account_keys_reach_graph_only_from_consent_version_4(
    async_client, capi_enabled, monkeypatch, caplog, consent_version
):
    requests: list[httpx.Request] = []

    def receive(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"events_received": 1})

    monkeypatch.setattr(
        meta_capi_service, "_transport_override", httpx.MockTransport(receive)
    )
    monkeypatch.setattr(settings, "frontend_base_url", "https://example.invalid")
    monkeypatch.setattr(settings, "meta_capi_graph_version", "v26.0")
    monkeypatch.setattr(settings, "meta_capi_test_event_code", None)
    email = f"capi_v{consent_version}_{uuid.uuid4().hex[:6]}@example.invalid"
    headers, user_id = await _register(async_client, email=email)
    request_headers = {
        **headers,
        "User-Agent": "Mozilla/5.0 (Identity chain test)",
        "X-Forwarded-For": "192.0.2.11",
    }
    smuggled = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(marketing_signal={"fbp": FBP, "consent_version": consent_version, "em": "0" * 64}),
        headers=request_headers,
    )
    assert smuggled.status_code == 422, smuggled.text

    with caplog.at_level(logging.INFO):
        response = await async_client.post(
            "/api/marketing/conversion-signal",
            json=_body(marketing_signal={"fbp": FBP, "consent_version": consent_version}),
            headers=request_headers,
        )

    assert response.status_code == 202, response.text
    assert response.json() == {"status": "accepted"}
    assert len(requests) == 1
    payload = json.loads(requests[0].content)
    user_data = payload["data"][0]["user_data"]
    base = {
        "fbp": FBP,
        "client_ip_address": "192.0.2.11",
        "client_user_agent": request_headers["User-Agent"],
    }
    em = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    external_id = hashlib.sha256(user_id.encode()).hexdigest()
    if consent_version >= 4:
        assert user_data == {**base, "em": em, "external_id": external_id}
    else:
        assert user_data == base
    serialized = json.dumps(payload)
    assert email not in serialized and user_id not in serialized
    for private in (email, user_id, em, external_id):
        assert private not in caplog.text


async def _decide(async_client, headers: dict[str, str], choice: str) -> None:
    """Writes a real row in the consent ledger, the way a device does."""
    response = await async_client.post(
        "/api/marketing/consent-decision",
        json={"choice": choice, "consent_version": 4},
        headers=headers,
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "recorded"}


async def test_a_withdrawal_on_another_device_outranks_this_devices_v4_grant(
    async_client, capi_enabled, recorded_sends
):
    headers, user_id = await _register(async_client)
    body = _body(marketing_signal={"fbp": FBP, "consent_version": 4})
    await _decide(async_client, headers, "granted")
    await _decide(async_client, headers, "declined")

    refused = await async_client.post(
        "/api/marketing/conversion-signal", json=body, headers=headers
    )
    assert refused.status_code == 202, refused.text
    assert refused.json() == {"status": "dropped"}
    assert recorded_sends == []

    await _decide(async_client, headers, "granted")
    accepted = await async_client.post(
        "/api/marketing/conversion-signal", json=body, headers=headers
    )
    assert accepted.json() == {"status": "accepted"}
    assert len(recorded_sends) == 1
    identity = recorded_sends[0]["identity"]
    assert identity is not None
    assert identity.external_id == hashlib.sha256(user_id.encode()).hexdigest()


async def test_drops_a_request_without_a_real_fbp(async_client, capi_enabled, recorded_sends):
    headers, _ = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(marketing_signal={"fbp": "not-a-meta-cookie", "consent_version": 2}),
        headers=headers,
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "dropped"}
    assert recorded_sends == []


@pytest.mark.parametrize("rejection", ["invalid_cookie", "missing_user_agent", "old_consent"])
async def test_invalid_signal_does_not_consume_the_registration_claim(
    async_client, capi_enabled, recorded_sends, rejection
):
    headers, _ = await _register(async_client)
    signal = {"fbp": FBP, "consent_version": 4}
    first_headers = {**headers, "User-Agent": "Registration test"}
    if rejection == "invalid_cookie":
        signal["fbp"] = "not-a-meta-cookie"
    elif rejection == "missing_user_agent":
        first_headers["User-Agent"] = ""
    else:
        signal["consent_version"] = 1

    refused = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(marketing_signal=signal), headers=first_headers,
    )
    assert refused.json() == {"status": "dropped"}
    assert recorded_sends == []

    body = _body(marketing_signal={"fbp": FBP, "consent_version": 4})
    accepted = await async_client.post(
        "/api/marketing/conversion-signal", json=body, headers=headers,
    )
    duplicate = await async_client.post(
        "/api/marketing/conversion-signal", json=body, headers=headers,
    )
    assert accepted.json() == {"status": "accepted"}
    assert duplicate.json() == {"status": "dropped"}
    assert len(recorded_sends) == 1
    assert recorded_sends[0]["event_id"] == EVENT_ID
    assert recorded_sends[0]["identity"] is not None


async def test_rejects_purchase_claims_and_unknown_fields(async_client, capi_enabled, recorded_sends):
    headers, _ = await _register(async_client)
    purchase = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(event_name="Purchase"),
        headers=headers,
    )
    assert purchase.status_code == 422, purchase.text
    smuggled = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(marketing_signal={"fbp": FBP, "consent_version": 2, "em": "visitor@example.invalid"}),
        headers=headers,
    )
    assert smuggled.status_code == 422, smuggled.text
    assert recorded_sends == []


async def test_answers_disabled_while_unconfigured(async_client, monkeypatch, recorded_sends):
    monkeypatch.setattr(settings, "meta_capi_access_token", None)
    monkeypatch.setattr(settings, "meta_pixel_id", None)
    headers, _ = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/conversion-signal", json=_body(), headers=headers
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "disabled"}
    assert recorded_sends == []


async def test_a_second_registration_claim_from_the_same_account_is_dropped(async_client, capi_enabled, recorded_sends):
    headers, _ = await _register(async_client)
    first = await async_client.post("/api/marketing/conversion-signal", json=_body(), headers=headers)
    second = await async_client.post("/api/marketing/conversion-signal", json=_body(), headers=headers)
    assert first.json() == {"status": "accepted"}
    assert second.json() == {"status": "dropped"}
    assert len(recorded_sends) == 1


async def _age_subject(user_id: str, *, days: int) -> None:
    from app import db as app_db

    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.auth_subjects
                   SET created_at = now() - make_interval(days => %s)
                 WHERE user_id = %s
                """,
                (days, user_id),
            )
            assert cur.rowcount == 1, "no auth subject to age"
        await conn.commit()


async def test_an_old_account_cannot_claim_a_registration(async_client, capi_enabled, recorded_sends):
    headers, user_id = await _register(async_client)
    await _age_subject(user_id, days=30)

    response = await async_client.post("/api/marketing/conversion-signal", json=_body(), headers=headers)

    assert response.json() == {"status": "dropped"}
    assert recorded_sends == []


async def test_an_account_just_inside_the_window_can(async_client, capi_enabled, recorded_sends):
    """The other side of the same gate, and the half the old test never had.

    Without it, `_account_is_fresh` returning False unconditionally would pass
    the test above and break every real registration — a fail-closed gate is
    only correct if something proves it also opens.
    """
    headers, user_id = await _register(async_client)
    await _age_subject(user_id, days=1)

    response = await async_client.post("/api/marketing/conversion-signal", json=_body(), headers=headers)

    assert response.json() == {"status": "accepted"}
    assert len(recorded_sends) == 1


async def test_a_subject_whose_age_cannot_be_read_is_not_thereby_fresh(
    async_client, capi_enabled, recorded_sends, monkeypatch
):
    from app.repositories import auth_subjects

    async def unreadable(user_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(auth_subjects, "subject_created_at", unreadable)
    headers, _ = await _register(async_client)

    response = await async_client.post("/api/marketing/conversion-signal", json=_body(), headers=headers)

    assert response.json() == {"status": "dropped"}
    assert recorded_sends == []


async def test_a_consent_below_the_current_version_is_dropped(async_client, capi_enabled, recorded_sends):
    headers, _ = await _register(async_client)
    response = await async_client.post(
        "/api/marketing/conversion-signal",
        json=_body(marketing_signal={"fbp": FBP, "consent_version": 1}),
        headers=headers,
    )
    assert response.json() == {"status": "dropped"}
    assert recorded_sends == []


@pytest.mark.parametrize(
    ("scenario", "expected_status", "expected_reason"),
    [
        ("valid", "accepted", "background_queued"),
        ("disabled", "disabled", "capi_disabled"),
        ("old_account", "dropped", "account_outside_window"),
        ("age_read_failed", "dropped", "account_age_lookup_failed"),
        ("age_unknown", "dropped", "account_age_unknown"),
        ("ledger_declined", "dropped", "ledger_declined"),
        ("ledger_read_failed", "dropped", "ledger_lookup_failed"),
        ("duplicate", "dropped", "duplicate_account"),
        ("invalid_fbp", "dropped", "invalid_fbp"),
        ("old_consent", "dropped", "outdated_consent_version"),
        ("missing_user_agent", "dropped", "missing_user_agent"),
    ],
)
async def test_gate_outcome_is_correlated_without_leaking_request_or_account(
    async_client, capi_enabled, recorded_sends, monkeypatch, caplog,
    scenario, expected_status, expected_reason,
):
    """202 alone cannot distinguish a queued twin from any rejected request.

    Exercise actual authenticated requests and the production log formatter;
    a database exception deliberately contains data that must never be logged.
    """
    from app.logging_context import (
        RequestContextFilter, pop_request_context, push_request_context, set_user_context,
    )
    from app.logging_utils import JSONFormatter
    from app.repositories import auth_subjects
    from app.routes import marketing_signals

    headers, user_id = await _register(async_client)
    fbc = "fb.1.1757700000001.IwAR2privateTestClick"
    private_exception = "database error for private@example.test: private-database-password"
    signal = {"fbp": FBP, "fbc": fbc, "consent_version": 2}
    headers.update({"User-Agent": "PrivateTestUA/1.0", "X-Forwarded-For": "192.0.2.19"})
    if scenario == "disabled":
        monkeypatch.setattr(settings, "meta_capi_access_token", None)
    elif scenario == "old_account":
        await _age_subject(user_id, days=30)
    elif scenario in {"age_read_failed", "age_unknown"}:
        async def unavailable(_user_id):
            if scenario == "age_read_failed":
                raise RuntimeError(private_exception)
            return None
        monkeypatch.setattr(auth_subjects, "subject_created_at", unavailable)
    elif scenario == "ledger_declined":
        await _decide(async_client, headers, "declined")
    elif scenario == "ledger_read_failed":
        from app.repositories import marketing_consent

        async def ledger_unavailable(*, user_id):
            raise RuntimeError(private_exception)
        monkeypatch.setattr(marketing_consent, "latest_decision", ledger_unavailable)
    elif scenario == "duplicate":
        first = await async_client.post(
            "/api/marketing/conversion-signal", json=_body(), headers=headers,
        )
        assert first.json() == {"status": "accepted"}
    elif scenario == "invalid_fbp":
        signal["fbp"] = "private-invalid-cookie"
    elif scenario == "old_consent":
        signal["consent_version"] = 1
    elif scenario == "missing_user_agent":
        headers["User-Agent"] = ""

    caplog.clear()
    with caplog.at_level(logging.INFO, logger=marketing_signals.__name__):
        response = await async_client.post(
            "/api/marketing/conversion-signal",
            json=_body(marketing_signal=signal), headers=headers,
        )
    records = [r for r in caplog.records if r.name == marketing_signals.__name__]
    assert len(records) == 1
    record = records[0]
    context_token = push_request_context("private-request-context")
    set_user_context(user_id)
    try:
        RequestContextFilter().filter(record)
        rendered = JSONFormatter().format(record)
    finally:
        set_user_context(None)
        pop_request_context(context_token)

    assert response.status_code == 202
    assert response.json() == {"status": expected_status}
    assert len(recorded_sends) == (1 if scenario in {"valid", "duplicate"} else 0)
    assert record.getMessage() == (
        f"meta_capi_registration_gate status={expected_status} reason={expected_reason} "
        f"event_id_sha256={hashlib.sha256(EVENT_ID.encode()).hexdigest()}"
    )
    assert record._aveli_safe_fields_only is True
    for private in (
        EVENT_ID, user_id, FBP, fbc, "private-invalid-cookie", "test-token",
        "PrivateTestUA/1.0", "192.0.2.19", "private-request-context",
        private_exception, "private@example.test", "private-database-password",
        headers["Authorization"],
    ):
        assert private not in rendered


@pytest.mark.parametrize("capi_active", [True, False])
async def test_withdrawing_consent_revokes_the_learners_unsent_signals(
    async_client, capi_enabled, monkeypatch, capi_active
):
    if not capi_active:
        monkeypatch.setattr(settings, "meta_capi_access_token", None)
    calls: list[str] = []

    async def fake_revoke(user_id):
        calls.append(user_id)
        return 2

    monkeypatch.setattr(meta_capi_service, "revoke_signals_for_user", fake_revoke)
    unauthenticated = await async_client.delete("/api/marketing/conversion-signal")
    assert unauthenticated.status_code == 401
    headers, user_id = await _register(async_client)
    response = await async_client.delete("/api/marketing/conversion-signal", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"status": "revoked", "revoked": 2}
    assert calls == [user_id]
