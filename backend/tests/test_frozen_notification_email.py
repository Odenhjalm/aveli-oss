"""The provider boundary is entirely HTTPX MockTransport; never live Resend."""

import asyncio
from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from app.services import email_service as service

pytestmark = pytest.mark.anyio("asyncio")
ENVELOPE = {
    "from": "old@example.test",
    "to": ["learner@example.test"],
    "subject": "Frozen",
    "text": "Frozen body",
}


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setattr(service.settings, "resend_api_key", "synthetic-local-secret")
    monkeypatch.setattr(service.settings, "email_from", "changed@example.test")
    original = httpx.AsyncClient
    seen = []

    def install(handler):
        def factory(**kwargs):
            seen.append(kwargs)
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(**kwargs)

        monkeypatch.setattr(service.httpx, "AsyncClient", factory)

    return install, seen


async def send(**extra):
    now = datetime.now(timezone.utc)
    return await service.send_frozen_notification_email(
        envelope=ENVELOPE,
        idempotency_key="stable-key",
        claim_until=now + timedelta(seconds=120),
        retry_until=now + timedelta(hours=23),
        **extra,
    )


@pytest.mark.parametrize(
    "status,body,outcome,reason,code",
    [
        (200, {"id": "observed-id"}, "accepted", "provider_accepted", None),
        (202, {}, "uncertain", "response_missing_id", None),
        (200, {"id": 55}, "uncertain", "response_missing_id", None),
        (200, {"id": "\r\nprivate"}, "uncertain", "response_missing_id", None),
        (
            429,
            {"name": "rate_limit_exceeded"},
            "rejected",
            "provider_retryable",
            "rate_limit_exceeded",
        ),
        (
            503,
            {"message": "private text"},
            "uncertain",
            "provider_retryable",
            "other_retryable_error",
        ),
        (
            409,
            {"name": "concurrent_idempotent_requests"},
            "rejected",
            "provider_retryable",
            "concurrent_idempotent_requests",
        ),
        (
            409,
            {"name": "invalid_idempotent_request"},
            "rejected",
            "provider_rejected",
            "invalid_idempotent_request",
        ),
        (
            422,
            {"name": "private-address@example.test"},
            "rejected",
            "provider_rejected",
            "other_permanent_rejection",
        ),
        (302, {}, "uncertain", "transport_network_error", None),
        (600, {}, "uncertain", "transport_network_error", None),
    ],
)
async def test_closed_observed_outcomes_exact_payload(
    transport, status, body, outcome, reason, code
):
    install, seen = transport
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, json=body, headers={"Retry-After": "91"})

    install(handler)
    result = await send()
    assert (result.outcome, result.reason_code, result.provider_code) == (
        outcome,
        reason,
        code,
    )
    assert len(requests) == 1
    assert json.loads(requests[0].content) == ENVELOPE
    assert requests[0].headers["Idempotency-Key"] == "stable-key"
    assert requests[0].url == httpx.URL("https://api.resend.com/emails")
    assert seen[0]["timeout"].connect == 5 and seen[0]["timeout"].read == 20
    assert seen[0]["follow_redirects"] is False
    if outcome == "rejected" or 500 <= status <= 599:
        assert result.retry_after_seconds == 91


@pytest.mark.parametrize("status", range(500, 600))
async def test_server_error_is_uncertain_and_preserves_observed_retry_facts(
    transport, status
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status, json={"name": "application_error"}, headers={"Retry-After": "97"}
        )

    transport[0](handler)
    result = await send()
    assert result == service.FrozenEmailOutcome(
        "uncertain", http_status=status, provider_code="application_error",
        reason_code="provider_retryable", retry_after_seconds=97,
    )
    assert len(requests) == 1
    assert requests[0].headers["Idempotency-Key"] == "stable-key"
    assert json.loads(requests[0].content) == ENVELOPE


@pytest.mark.parametrize(
    "error,reason",
    [
        (httpx.ReadTimeout, "transport_timeout"),
        (httpx.ConnectError, "transport_network_error"),
    ],
)
async def test_network_uncertainty_no_hidden_retries(transport, error, reason):
    calls = []

    def handler(request):
        calls.append(request)
        raise error("private secret", request=request)

    transport[0](handler)
    result = await send()
    assert (
        result.outcome == "uncertain"
        and result.reason_code == reason
        and len(calls) == 1
    )


@pytest.mark.parametrize("boundary", ["claim", "retry"])
async def test_deadline_and_missing_configuration_never_start_io(
    transport, monkeypatch, boundary
):
    def forbidden(request):
        raise AssertionError("provider must not run")

    transport[0](forbidden)
    now = datetime.now(timezone.utc)
    result = await service.send_frozen_notification_email(
        envelope=ENVELOPE,
        idempotency_key="k",
        claim_until=now + timedelta(seconds=29 if boundary == "claim" else 120),
        retry_until=now + (
            timedelta(seconds=29) if boundary == "retry" else timedelta(hours=23)
        ),
    )
    assert result == service.FrozenEmailOutcome(
        "uncertain", reason_code=(
            "transport_cancelled" if boundary == "claim" else "retry_deadline"
        ),
    )
    monkeypatch.setattr(service.settings, "resend_api_key", "")
    with pytest.raises(service.EmailTransportUnavailableError):
        await send()
    assert transport[1] == []


async def test_total_async_timeout_cancels_request(transport, monkeypatch):
    stopped = asyncio.Event()

    async def handler(request):
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    transport[0](handler)
    monkeypatch.setattr(service, "FROZEN_EMAIL_BUDGET_SECONDS", 0.02)
    result = await send()
    assert result.reason_code == "transport_timeout" and stopped.is_set()


@pytest.mark.parametrize("boundary", ["claim", "retry"])
async def test_client_setup_consumes_budget_before_io(monkeypatch, boundary):
    now = datetime.now(timezone.utc)
    observed = [now]

    class Clock:
        @staticmethod
        def now(tz):
            return observed[0]

    class DelayedClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            observed[0] = now + timedelta(seconds=15)
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            raise AssertionError("budget no longer fits")

    monkeypatch.setattr(service.settings, "resend_api_key", "local")
    monkeypatch.setattr(service, "datetime", Clock)
    monkeypatch.setattr(service.httpx, "AsyncClient", DelayedClient)
    result = await service.send_frozen_notification_email(
        envelope=ENVELOPE,
        idempotency_key="same",
        claim_until=now + timedelta(seconds=40 if boundary == "claim" else 120),
        retry_until=now + (
            timedelta(seconds=40) if boundary == "retry" else timedelta(hours=23)
        ),
    )
    assert result == service.FrozenEmailOutcome(
        "uncertain", reason_code=(
            "transport_cancelled" if boundary == "claim" else "retry_deadline"
        ),
    )


def test_retry_after_http_date_and_invalid_values():
    now = datetime(2026, 9, 30, tzinfo=timezone.utc)
    assert service._retry_after_seconds("Wed, 30 Sep 2026 00:02:00 GMT", now=now) == 120
    for value in ("-1", "invalid", "1.5", "Wed, 30 Sep 2026 00:02:00"):
        assert service._retry_after_seconds(value, now=now) is None
