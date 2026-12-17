
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from starlette.requests import Request

from app.config import settings
from app.services import meta_capi_service as capi


pytestmark = pytest.mark.anyio

FBP = "fb.1.1757700000000.1234567890"
FBC = "fb.1.1757700000001.IwAR2abc_DEF-ghi"
ORDER_ID = "ea67aae6-1b2d-50fc-a0b6-3aac3339d2a4"


def _request(*, ip: str = "203.0.113.7", user_agent: str = "UA/1.0", forwarded: str | None = None) -> Request:
    headers = [(b"user-agent", user_agent.encode())]
    if forwarded:
        headers.append((b"x-forwarded-for", forwarded.encode()))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": headers,
        "client": (ip, 12345),
        "query_string": b"",
    }
    return Request(scope)


@pytest.fixture
def capi_enabled(monkeypatch):
    monkeypatch.setattr(settings, "meta_capi_access_token", "test-token")
    monkeypatch.setattr(settings, "meta_pixel_id", "1000000000000001")
    monkeypatch.setattr(settings, "meta_capi_test_event_code", None)
    monkeypatch.setattr(settings, "meta_capi_graph_version", "v26.0")
    monkeypatch.setattr(settings, "frontend_base_url", "https://example.invalid")
    monkeypatch.setattr(settings, "meta_capi_min_consent_version", 2)
    yield
    capi.set_transport_for_tests(None)


@pytest.fixture
def capi_disabled(monkeypatch):
    monkeypatch.setattr(settings, "meta_capi_access_token", None)
    monkeypatch.setattr(settings, "meta_pixel_id", None)


class _Ledger:

    def __init__(self):
        self.latest: dict[str, Any] = {}
        self.reads: list[str] = []

    async def latest_decision(self, *, user_id):
        self.reads.append(str(user_id))
        answer = self.latest.get(str(user_id))
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            return None
        return {"choice": answer, "consent_version": 4, "decided_at": datetime.now(timezone.utc)}


@pytest.fixture(autouse=True)
def ledger(monkeypatch):
    """Keeps every test here off the real ledger table."""
    fake = _Ledger()
    monkeypatch.setattr(capi.marketing_consent_repo, "latest_decision", fake.latest_decision)
    return fake


class _Graph:
    """Fake graph.facebook.com: records every request, answers as configured."""

    def __init__(self, *, status_code: int = 200, body: dict[str, Any] | None = None):
        self.requests: list[httpx.Request] = []
        self.status_code = status_code
        self.body = body if body is not None else {"events_received": 1, "fbtrace_id": "trace-1"}

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status_code, json=self.body)

        return httpx.MockTransport(handler)

    def payload(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content.decode())


class _Orders:
    """In-memory stand-in for the two orders-repo calls the service uses."""

    def __init__(self, rows: dict[str, dict[str, Any]]):
        self.rows = rows
        self.patches: list[tuple[str, dict[str, Any]]] = []

    async def get_order(self, order_id, *, conn=None):
        row = self.rows.get(str(order_id))
        return dict(row) if row else None

    async def merge_order_metadata(self, order_id, patch, *, conn=None):
        self.patches.append((str(order_id), dict(patch)))
        row = self.rows.setdefault(str(order_id), {"id": str(order_id), "metadata": {}})
        metadata = dict(row.get("metadata") or {})
        metadata.update(patch)
        row["metadata"] = metadata
        return dict(row)

    async def list_paid_orders_with_pending_meta_capi(self, *, limit=50):
        return [
            dict(row)
            for row in self.rows.values()
            if row.get("status") == "paid"
            and (row.get("metadata") or {}).get("meta_capi", {}).get("status") in {"pending", "failed", "sending"}
        ][:limit]

    async def merge_order_metadata_if_status(self, order_id, patch, *, allowed_statuses, conn=None):
        row = self.rows.get(str(order_id))
        if row is None:
            return None
        current = ((row.get("metadata") or {}).get("meta_capi") or {}).get("status")
        if current not in set(allowed_statuses):
            return None
        return await self.merge_order_metadata(order_id, patch, conn=conn)

    async def list_orders_with_stale_meta_capi(self, *, older_than, limit=200):
        out = []
        for row in self.rows.values():
            entry = (row.get("metadata") or {}).get("meta_capi") or {}
            if entry.get("status") not in {"pending", "failed", "sending"}:
                continue
            captured = capi._parse_datetime(entry.get("captured_at"))
            if captured is not None and captured < older_than:
                out.append(dict(row))
        return out[:limit]

    async def list_orders_with_unsent_meta_capi_for_user(self, user_id, *, limit=200):
        return [
            dict(row)
            for row in self.rows.values()
            if str(row.get("user_id")) == str(user_id)
            and ((row.get("metadata") or {}).get("meta_capi") or {}).get("status") in {"pending", "failed", "sending"}
        ][:limit]

    def install(self, monkeypatch):
        monkeypatch.setattr(capi.orders_repo, "get_order", self.get_order)
        monkeypatch.setattr(capi.orders_repo, "merge_order_metadata", self.merge_order_metadata)
        monkeypatch.setattr(capi.orders_repo, "merge_order_metadata_if_status", self.merge_order_metadata_if_status)
        monkeypatch.setattr(
            capi.orders_repo,
            "list_paid_orders_with_pending_meta_capi",
            self.list_paid_orders_with_pending_meta_capi,
        )
        monkeypatch.setattr(capi.orders_repo, "list_orders_with_stale_meta_capi", self.list_orders_with_stale_meta_capi)
        monkeypatch.setattr(
            capi.orders_repo,
            "list_orders_with_unsent_meta_capi_for_user",
            self.list_orders_with_unsent_meta_capi_for_user,
        )


def _pending_entry(**overrides: Any) -> dict[str, Any]:
    entry = {
        "fbp": FBP,
        "fbc": FBC,
        "client_ip": "203.0.113.7",
        "client_user_agent": "UA/1.0",
        "consent_version": 2,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
        "attempts": 0,
        "paid_at": datetime.now(timezone.utc).isoformat(),
        "amount_cents": 13000,
        "currency": "sek",
    }
    entry.update(overrides)
    return entry


# ---------------------------------------------------------------- signal


def test_parse_signal_requires_a_real_fbp_and_a_recorded_consent_version():
    assert capi.parse_signal_payload({"fbp": FBP, "fbc": FBC, "consent_version": 2}) == (FBP, FBC, 2)
    assert capi.parse_signal_payload({"fbp": FBP, "consent_version": 2}) == (FBP, None, 2)
    # malformed cookies never pass through
    assert capi.parse_signal_payload({"fbp": "not-a-cookie", "consent_version": 2}) is None
    assert capi.parse_signal_payload({"fbp": FBP, "fbc": "junk", "consent_version": 2}) == (FBP, None, 2)
    # consent version 0 / missing / bool is not a recorded consent
    assert capi.parse_signal_payload({"fbp": FBP, "consent_version": 0}) is None
    assert capi.parse_signal_payload({"fbp": FBP}) is None
    assert capi.parse_signal_payload({"fbp": FBP, "consent_version": True}) is None
    assert capi.parse_signal_payload(None) is None
    assert capi.parse_signal_payload("fb.1.1.1") is None


def test_capture_signal_reads_ip_and_user_agent_from_the_learners_request():
    signal = capi.capture_signal(
        {"fbp": FBP, "consent_version": 2},
        _request(ip="10.0.0.1", user_agent="Mozilla/5.0 Test", forwarded="198.51.100.9, 10.0.0.1"),
    )
    assert signal is not None
    assert signal.client_ip == "198.51.100.9"  # first hop of X-Forwarded-For
    assert signal.client_user_agent == "Mozilla/5.0 Test"
    assert signal.fbc is None
    assert signal.consent_version == 2


def test_capture_signal_is_none_without_fbp():
    assert capi.capture_signal({"consent_version": 2}, _request()) is None
    assert capi.capture_signal({"fbp": "", "consent_version": 2}, _request()) is None


def test_capture_signal_requires_a_user_agent_because_meta_does(capi_enabled):
    assert capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request(user_agent="")) is None
    assert capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request(user_agent="   ")) is None


def test_capture_signal_forwards_only_literal_ip_addresses(capi_enabled):
    forged = capi.capture_signal(
        {"fbp": FBP, "consent_version": 2},
        _request(ip="10.0.0.1", forwarded="unknown, 10.0.0.1"),
    )
    assert forged is not None and forged.client_ip == "10.0.0.1"  # junk first hop skipped
    text = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request(ip="not-an-ip"))
    assert text is not None and text.client_ip is None
    v6 = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request(ip="::1", forwarded="[2001:db8::7]:443"))
    assert v6 is not None and v6.client_ip == "2001:db8::7"


def test_a_consent_below_the_current_banner_version_is_not_a_consent(capi_enabled, monkeypatch):
    monkeypatch.setattr(settings, "meta_capi_min_consent_version", 2)
    assert capi.parse_signal_payload({"fbp": FBP, "consent_version": 1}) is None
    assert capi.parse_signal_payload({"fbp": FBP, "consent_version": 2}) == (FBP, None, 2)
    stale = _pending_entry(consent_version=1)
    assert capi.signal_from_metadata(stale) is None


def test_stored_records_are_revalidated_before_they_are_forwarded(capi_enabled):
    planted = _pending_entry(client_ip="203.0.113.7; DROP TABLE", client_user_agent="")
    assert capi.signal_from_metadata(planted) is None  # no UA → nothing to send
    planted = _pending_entry(client_ip="203.0.113.7; DROP TABLE")
    signal = capi.signal_from_metadata(planted)
    assert signal is not None and signal.client_ip is None  # junk IP dropped, event still valid


# ---------------------------------------------------------------- payload


def test_build_event_carries_only_dp_mpi_111_keys(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "fbc": FBC, "consent_version": 2}, _request())
    event = capi.build_event(
        event_name="Purchase",
        event_id=ORDER_ID,
        signal=signal,
        event_time=datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc),
        source_path=capi.SOURCE_PATH_PURCHASE,
        custom_data=capi.purchase_custom_data(13000, "SEK"),
    )
    assert event["event_name"] == "Purchase"
    assert event["event_id"] == ORDER_ID
    assert event["action_source"] == "website"
    assert event["event_source_url"] == "https://example.invalid/#/checkout/return"
    assert event["event_time"] == int(datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc).timestamp())
    assert event["custom_data"] == {"value": 130.0, "currency": "sek"}
    assert set(event["user_data"]) == {"fbp", "fbc", "client_ip_address", "client_user_agent"}
    assert set(event["user_data"]) <= capi.ALLOWED_USER_DATA_KEYS
    serialized = json.dumps(event)
    for forbidden in ("em", "ph", "external_id", "fn", "ln", "email", "user_id"):
        assert f'"{forbidden}"' not in serialized


def test_the_allowed_key_list_is_exactly_dp_mpi_111():
    assert capi.ALLOWED_USER_DATA_KEYS == frozenset(
        {"client_ip_address", "client_user_agent", "fbp", "fbc", "em", "external_id"}
    )
    assert capi.IDENTITY_USER_DATA_KEYS == frozenset({"em", "external_id"})
    assert capi.IDENTITY_USER_DATA_KEYS <= capi.ALLOWED_USER_DATA_KEYS
    assert capi.MIN_CONSENT_VERSION_FOR_IDENTITY == 4


# ---------------------------------------------------------------- hashed identity

EMAIL = "  person-8a551b22@example.invalid "
USER_ID = "0be986cb-10ac-5ddb-a6b9-ac5e8e91bb87"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def test_email_is_trimmed_lower_cased_and_hashed_once():
    expected = hashlib.sha256(b"person-8a551b22@example.invalid").hexdigest()
    assert capi.normalized_email_sha256(EMAIL) == expected
    assert capi.normalized_email_sha256("person-8a551b22@example.invalid") == expected
    assert _HEX64.fullmatch(expected)
    for junk in (None, "", "   ", "malformed.example.invalid", 42):
        assert capi.normalized_email_sha256(junk) is None


def test_external_id_is_the_hash_of_the_canonical_uuid_text():
    expected = hashlib.sha256(USER_ID.encode()).hexdigest()
    assert capi.external_id_sha256(USER_ID) == expected
    assert capi.external_id_sha256(USER_ID.upper()) == expected
    assert capi.external_id_sha256(f" {USER_ID} ") == expected
    assert _HEX64.fullmatch(expected)
    for junk in (None, "", "u1", "not-a-uuid", 42):
        assert capi.external_id_sha256(junk) is None


def test_hashed_identity_exists_only_from_consent_version_4():
    for older in (1, 2, 3):
        assert capi.hashed_identity(consent_version=older, email=EMAIL, user_id=USER_ID) is None
    assert capi.hashed_identity(consent_version=True, email=EMAIL, user_id=USER_ID) is None
    identity = capi.hashed_identity(consent_version=4, email=EMAIL, user_id=USER_ID)
    assert identity == capi.HashedIdentity(
        em=hashlib.sha256(b"person-8a551b22@example.invalid").hexdigest(),
        external_id=hashlib.sha256(USER_ID.encode()).hexdigest(),
    )
    only_account = capi.hashed_identity(consent_version=5, email=None, user_id=USER_ID)
    assert only_account is not None and only_account.em is None
    assert capi.hashed_identity(consent_version=4, email="", user_id="junk") is None


def test_a_v4_event_carries_the_hashed_identity_and_nothing_raw(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "fbc": FBC, "consent_version": 4}, _request())
    identity = capi.hashed_identity(consent_version=4, email=EMAIL, user_id=USER_ID)
    event = capi.build_event(
        event_name="CompleteRegistration",
        event_id="c55dc050-0c08-5e33-a1dc-333213610810",
        signal=signal,
        event_time=None,
        source_path=capi.SOURCE_PATH_REGISTRATION,
        identity=identity,
    )
    assert set(event["user_data"]) == capi.ALLOWED_USER_DATA_KEYS
    assert event["user_data"]["em"] == identity.em
    assert event["user_data"]["external_id"] == identity.external_id
    serialized = json.dumps(event)
    for raw in (EMAIL, EMAIL.strip(), EMAIL.strip().lower(), USER_ID, USER_ID.upper()):
        assert raw not in serialized
    for forbidden in ("ph", "fn", "ln", "email", "user_id"):
        assert f'"{forbidden}"' not in serialized


def test_a_v4_event_without_identity_keeps_the_four_base_keys(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "fbc": FBC, "consent_version": 4}, _request())
    event = capi.build_event(
        event_name="Purchase", event_id=ORDER_ID, signal=signal, event_time=None,
        source_path=capi.SOURCE_PATH_PURCHASE,
    )
    assert set(event["user_data"]) == {"fbp", "fbc", "client_ip_address", "client_user_agent"}


def test_identity_on_an_older_consent_is_refused_not_sent(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 3}, _request())
    identity = capi.HashedIdentity(
        em=hashlib.sha256(b"person-8a551b22@example.invalid").hexdigest(),
        external_id=hashlib.sha256(USER_ID.encode()).hexdigest(),
    )
    with pytest.raises(capi.MetaCapiError, match="consent version 4"):
        capi.build_event(
            event_name="Purchase", event_id=ORDER_ID, signal=signal, event_time=None,
            source_path=capi.SOURCE_PATH_PURCHASE, identity=identity,
        )


def test_a_raw_value_in_the_identity_is_dropped_never_hashed_again(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 4}, _request())
    event = capi.build_event(
        event_name="Purchase", event_id=ORDER_ID, signal=signal, event_time=None,
        source_path=capi.SOURCE_PATH_PURCHASE,
        identity=capi.HashedIdentity(em=EMAIL, external_id=USER_ID),
    )
    assert not set(event["user_data"]) & capi.IDENTITY_USER_DATA_KEYS
    serialized = json.dumps(event)
    assert EMAIL not in serialized and USER_ID not in serialized


def test_build_event_refuses_a_query_string_in_the_source_url(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request())
    with pytest.raises(capi.MetaCapiError):
        capi.build_event(
            event_name="Purchase",
            event_id=ORDER_ID,
            signal=signal,
            event_time=None,
            source_path="#/checkout/return?session_id=cs_123",
        )


def test_build_event_refuses_an_unsafe_event_id(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request())
    with pytest.raises(capi.MetaCapiError):
        capi.build_event(
            event_name="Purchase",
            event_id="short",
            signal=signal,
            event_time=None,
            source_path=capi.SOURCE_PATH_PURCHASE,
        )


def test_future_event_times_are_clamped_to_now(capi_enabled):
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request())
    before = int(datetime.now(timezone.utc).timestamp())
    event = capi.build_event(
        event_name="Purchase",
        event_id=ORDER_ID,
        signal=signal,
        event_time=datetime.now(timezone.utc) + timedelta(days=3),
        source_path=capi.SOURCE_PATH_PURCHASE,
    )
    assert before <= event["event_time"] <= int(datetime.now(timezone.utc).timestamp())


def test_purchase_custom_data_mirrors_the_pixel_and_never_guesses():
    assert capi.purchase_custom_data(13000, "SEK") == {"value": 130.0, "currency": "sek"}
    assert capi.purchase_custom_data(None, "sek") == {}
    assert capi.purchase_custom_data(13000, None) == {}
    assert capi.purchase_custom_data(True, "sek") == {}


# ---------------------------------------------------------------- transport


async def test_send_events_posts_to_the_dataset_with_the_token_in_the_body(capi_enabled, monkeypatch):
    monkeypatch.setattr(settings, "meta_capi_test_event_code", "TEST12345")
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request())
    event = capi.build_event(
        event_name="CompleteRegistration",
        event_id="c55dc050-0c08-5e33-a1dc-333213610810",
        signal=signal,
        event_time=None,
        source_path=capi.SOURCE_PATH_REGISTRATION,
    )
    result = await capi.send_events([event])
    assert result["events_received"] == 1
    request = graph.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://graph.facebook.com/v26.0/1000000000000001/events"
    assert "access_token" not in str(request.url)  # never in the URL, never in logs
    body = graph.payload()
    assert body["access_token"] == "test-token"
    assert body["test_event_code"] == "TEST12345"
    assert body["data"] == [event]


async def test_send_events_turns_a_graph_error_into_a_failure(capi_enabled):
    graph = _Graph(status_code=400, body={"error": {"message": "bad", "code": 100}})
    capi.set_transport_for_tests(graph.transport())
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request())
    event = capi.build_event(
        event_name="Purchase", event_id=ORDER_ID, signal=signal, event_time=None,
        source_path=capi.SOURCE_PATH_PURCHASE,
    )
    with pytest.raises(capi.MetaCapiError, match="graph_error:status=400:code=100"):
        await capi.send_events([event])


async def test_nothing_is_sent_while_the_surface_is_disabled(capi_disabled):
    assert capi.enabled() is False
    signal = capi.ConversionSignal(FBP, None, None, None, 2, datetime.now(timezone.utc))
    assert await capi.report_complete_registration(
        event_id="c55dc050-0c08-5e33-a1dc-333213610810",
        signal=signal,
    ) == "disabled"
    assert await capi.report_purchase_for_order(ORDER_ID, amount_cents=1, currency="sek", event_time=None) == "disabled"
    assert await capi.retry_pending_purchases() == {}


# ---------------------------------------------------------------- registration


async def test_complete_registration_shares_the_pixels_event_id(capi_enabled):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    signal = capi.capture_signal({"fbp": FBP, "fbc": FBC, "consent_version": 2}, _request())
    outcome = await capi.report_complete_registration(
        event_id="c55dc050-0c08-5e33-a1dc-333213610810", signal=signal
    )
    assert outcome == "sent"
    event = graph.payload()["data"][0]
    assert event["event_name"] == "CompleteRegistration"
    assert event["event_id"] == "c55dc050-0c08-5e33-a1dc-333213610810"
    assert event["event_source_url"] == "https://example.invalid/#/signup"
    assert "custom_data" not in event
    assert event["user_data"]["fbp"] == FBP
    assert event["user_data"]["fbc"] == FBC


@pytest.mark.parametrize("consent_version", [2, 4])
@pytest.mark.parametrize(
    ("graph_status", "graph_body", "expected_status", "expected_receipt"),
    [
        (200, {"events_received": 1}, "sent", "events_received=1"),
        (200, {"events_received": 0}, "sent", "events_received=0"),
        (200, {"events_received": "untrusted-response-value"}, "sent", "events_received=None"),
        (400, {"error": {"code": 100}}, "failed", "graph_error:status=400:code=100"),
    ],
)
async def test_registration_receipt_is_correlatable_without_request_identity(
    capi_enabled, caplog, graph_status, graph_body, expected_status, expected_receipt,
    consent_version,
):
    from app.logging_context import RequestContextFilter, pop_request_context, push_request_context, set_user_context
    from app.logging_utils import JSONFormatter

    graph = _Graph(status_code=graph_status, body=graph_body)
    capi.set_transport_for_tests(graph.transport())
    event_id = "c55dc050-0c08-5e33-a1dc-333213610810"
    signal = capi.capture_signal(
        {"fbp": FBP, "fbc": FBC, "consent_version": consent_version}, _request()
    )
    identity = capi.hashed_identity(
        consent_version=consent_version, email=EMAIL, user_id=USER_ID
    )
    assert (identity is not None) == (consent_version >= 4)
    context_token = push_request_context("private-request-context")
    set_user_context("private-account-context")
    try:
        with caplog.at_level(logging.INFO, logger=capi.__name__):
            outcome = await capi.report_complete_registration(
                event_id=event_id, signal=signal, identity=identity
            )
        record = next(
            record for record in caplog.records
            if record.name == capi.__name__
            and record.getMessage().startswith("meta_capi_registration_")
        )
        RequestContextFilter().filter(record)
        rendered = JSONFormatter().format(record)
    finally:
        set_user_context(None)
        pop_request_context(context_token)

    assert outcome == expected_status
    assert expected_receipt in rendered
    assert f"event_id_sha256={hashlib.sha256(event_id.encode()).hexdigest()}" in rendered
    assert record._aveli_safe_fields_only is True
    for sensitive in (
        event_id, FBP, FBC, "203.0.113.7", "UA/1.0", "test-token",
        "private-request-context", "private-account-context", "untrusted-response-value",
        EMAIL.strip(), EMAIL.strip().lower(), USER_ID,
        capi.normalized_email_sha256(EMAIL), capi.external_id_sha256(USER_ID),
    ):
        assert sensitive not in rendered
    sent = graph.payload()["data"][0]
    assert sent["event_id"] == event_id
    if consent_version >= 4:
        assert sent["user_data"]["em"] == capi.normalized_email_sha256(EMAIL)
        assert sent["user_data"]["external_id"] == capi.external_id_sha256(USER_ID)
    else:
        assert not set(sent["user_data"]) & capi.IDENTITY_USER_DATA_KEYS


@pytest.mark.parametrize("appendix", ["", ".Bg", ".AQYCAQAA"])
async def test_registration_click_receipt_distinguishes_stale_clicks_and_other_events(
    capi_enabled, caplog, appendix
):
    event_id = "c55dc050-0c08-5e33-a1dc-333213610810"
    other_event_id = "f752be46-e731-54a2-9195-b6c83cbb5076"
    arrival_click_id = FBC.split(".", 3)[3]
    expected = hashlib.sha256(
        f"aveli:registration-click:v1\0{event_id}\0{arrival_click_id}".encode()
    ).hexdigest()
    observations = []
    # A stale cookie must fail the arrival comparison. A separate registration
    # with the same cookie must not produce a reusable cross-event digest.
    for current_event_id, cookie in (
        (event_id, FBC + appendix),
        (event_id, "fb.1.1757700000001.PreviousClick" + appendix),
        (other_event_id, FBC + appendix),
    ):
        graph = _Graph()
        capi.set_transport_for_tests(graph.transport())
        signal = capi.capture_signal(
            {"fbp": FBP + appendix, "fbc": cookie, "consent_version": 2}, _request()
        )
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=capi.__name__):
            assert await capi.report_complete_registration(
                event_id=current_event_id, signal=signal
            ) == "sent"
        event = graph.payload()["data"][0]
        assert event["user_data"]["fbc"] == cookie
        assert event["user_data"]["fbp"] == FBP + appendix
        assert set(event["user_data"]) == {"fbp", "fbc", "client_ip_address", "client_user_agent"}
        assert "fbc_click_event_sha256" not in json.dumps(event)
        record = next(
            r for r in caplog.records
            if r.getMessage().startswith("meta_capi_registration_sent ")
        )
        message = record.getMessage()
        digest = message.split("fbc_click_event_sha256=", 1)[1]
        observations.append(digest)
        assert record._aveli_safe_fields_only is True
        assert "events_received=1" in message
        for value in (current_event_id, cookie, cookie.split(".", 3)[3], FBP):
            assert value not in message
    assert observations[0] == expected
    assert observations[1] != expected
    assert observations[2] != expected
    assert len(set(observations)) == 3


@pytest.mark.parametrize("appendix", ["AQ", "Ag", "Aw", "BA", "BQ", "Bg", "AQYCAQAA"])
def test_meta_cookie_appendix_survives_signal_metadata(capi_enabled, appendix):
    raw = {"fbp": FBP + "." + appendix, "fbc": FBC + "." + appendix, "consent_version": 2}
    signal = capi.capture_signal(raw, _request())
    assert signal is not None
    assert signal.fbp == raw["fbp"] and signal.fbc == raw["fbc"]
    restored = capi.signal_from_metadata(capi.signal_to_metadata(signal))
    assert restored == signal


@pytest.mark.parametrize(
    "appendix",
    ["", "AB", "AQ.Bg", "abcdefg", "abcdefghi", "abc defg", "AQYCAQAA;extra=x", "åååååååå"],
)
def test_invalid_appendix_does_not_bypass_cookie_validation(capi_enabled, appendix):
    raw = {"fbp": FBP + "." + appendix, "consent_version": 2}
    assert capi.capture_signal(raw, _request()) is None
    assert capi.signal_rejection_reason(raw, _request()) == "invalid_fbp"
    # fbc is optional: a malformed one is omitted, never repaired or forwarded.
    raw = {"fbp": FBP, "fbc": FBC + "." + appendix, "consent_version": 2}
    signal = capi.capture_signal(raw, _request())
    assert signal is not None and signal.fbc is None


def test_long_cookies_with_appendix_fit_the_request_schema(capi_enabled):
    from app.schemas import MarketingConversionSignal

    fbp = "fb.1.1757700000000000." + "1" * 64 + ".AQYCAQAA"
    fbc = "fb.1.1757700000000000." + "a" * 512 + ".AQYCAQAA"
    raw = MarketingConversionSignal(fbp=fbp, fbc=fbc, consent_version=2)
    assert capi.parse_signal_payload(raw.model_dump()) == (fbp, fbc, 2)


@pytest.mark.parametrize("cookie", [None, "invalid-cookie"])
async def test_registration_without_valid_click_cookie_has_no_click_receipt(
    capi_enabled, caplog, cookie
):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    signal = capi.capture_signal(
        {"fbp": FBP, "fbc": cookie, "consent_version": 2}, _request()
    )
    with caplog.at_level(logging.INFO, logger=capi.__name__):
        assert await capi.report_complete_registration(
            event_id="c55dc050-0c08-5e33-a1dc-333213610810", signal=signal
        ) == "sent"
    assert "fbc" not in graph.payload()["data"][0]["user_data"]
    assert "fbc_click_event_sha256=None" in caplog.text
    assert "invalid-cookie" not in caplog.text


async def test_registration_task_failure_keeps_only_hash_and_error_type(
    capi_enabled, monkeypatch, caplog
):
    async def fail(**kwargs):
        raise RuntimeError("private failure details")

    monkeypatch.setattr(capi, "report_complete_registration", fail)
    event_id = "c55dc050-0c08-5e33-a1dc-333213610810"
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 2}, _request())
    with caplog.at_level(logging.WARNING, logger=capi.__name__):
        await capi.report_complete_registration_safely(event_id=event_id, signal=signal)
    record = next(r for r in caplog.records if r.name == capi.__name__)
    assert "error_type=RuntimeError" in record.getMessage()
    assert f"event_id_sha256={hashlib.sha256(event_id.encode()).hexdigest()}" in record.getMessage()
    assert record._aveli_safe_fields_only is True
    assert "private failure details" not in record.getMessage()
    assert event_id not in record.getMessage()


async def test_the_background_task_passes_the_identity_through(capi_enabled):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    signal = capi.capture_signal({"fbp": FBP, "consent_version": 4}, _request())
    identity = capi.hashed_identity(consent_version=4, email=EMAIL, user_id=USER_ID)
    await capi.report_complete_registration_safely(
        event_id="c55dc050-0c08-5e33-a1dc-333213610810", signal=signal, identity=identity
    )
    user_data = graph.payload()["data"][0]["user_data"]
    assert user_data["em"] == identity.em
    assert user_data["external_id"] == identity.external_id


# ---------------------------------------------------------------- purchase


async def test_purchase_is_sent_from_the_stored_signal_and_then_minimised(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 99900,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry()},
            }
        }
    )
    orders.install(monkeypatch)

    outcome = await capi.report_purchase_for_order(ORDER_ID, amount_cents=99900, currency="sek", event_time=None)

    assert outcome == "sent"
    event = graph.payload()["data"][0]
    assert event["event_name"] == "Purchase"
    assert event["event_id"] == ORDER_ID  # the pixel's eventID is the order id too
    # the settlement-stamped amount wins over the caller's figure
    assert event["custom_data"] == {"value": 130.0, "currency": "sek"}
    assert event["user_data"]["client_ip_address"] == "203.0.113.7"
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "sent"
    assert stored["fbtrace_id"] == "trace-1"
    assert stored["events_received"] == 1
    assert stored["attempts"] == 1
    for key in ("fbp", "fbc", "client_ip", "client_user_agent"):
        assert stored[key] is None
    assert stored["consent_version"] == 2


def _owned_order(consent_version: int) -> dict[str, Any]:
    return {
        ORDER_ID: {
            "id": ORDER_ID,
            "user_id": USER_ID,
            "status": "paid",
            "amount_cents": 13000,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry(consent_version=consent_version)},
        }
    }


def _subject_lookup(monkeypatch, answer):
    """Replaces the auth-subject read; `answer` is a row, None or an exception."""
    calls: list[str] = []

    async def get_auth_subject(user_id):
        calls.append(str(user_id))
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(capi.auth_subjects_repo, "get_auth_subject", get_auth_subject)
    return calls


async def test_a_v4_purchase_carries_the_owners_hashed_identity_and_stores_none(
    capi_enabled, monkeypatch, caplog
):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(_owned_order(4))
    orders.install(monkeypatch)
    calls = _subject_lookup(
        monkeypatch,
        {"user_id": USER_ID, "email": "person-8a551b22@example.invalid", "deletion_state": "active"},
    )

    with caplog.at_level(logging.INFO, logger=capi.__name__):
        outcome = await capi.report_purchase_for_order(
            ORDER_ID, amount_cents=13000, currency="sek", event_time=None
        )

    assert outcome == "sent"
    assert calls == [USER_ID]
    user_data = graph.payload()["data"][0]["user_data"]
    assert set(user_data) == capi.ALLOWED_USER_DATA_KEYS
    assert user_data["em"] == hashlib.sha256(b"person-8a551b22@example.invalid").hexdigest()
    assert user_data["external_id"] == hashlib.sha256(USER_ID.encode()).hexdigest()
    assert "person-8a551b22@example.invalid" not in json.dumps(graph.payload())
    # Nothing about the account is written back onto the order, in any patch.
    for _, patch in orders.patches:
        stored = json.dumps(patch)
        for private in ("person-8a551b22@example.invalid", user_data["em"], user_data["external_id"]):
            assert private not in stored
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "sent" and stored["consent_version"] == 4
    assert not set(stored) & {"em", "external_id", "email"}
    for private in ("person-8a551b22@example.invalid", user_data["em"], user_data["external_id"]):
        assert private not in caplog.text


@pytest.mark.parametrize("consent_version", [2, 3])
async def test_an_older_purchase_consent_never_looks_the_account_up(
    capi_enabled, monkeypatch, consent_version
):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(_owned_order(consent_version))
    orders.install(monkeypatch)
    calls = _subject_lookup(
        monkeypatch,
        {"user_id": USER_ID, "email": "person-8a551b22@example.invalid", "deletion_state": "active"},
    )
    assert await capi.report_purchase_for_order(
        ORDER_ID, amount_cents=13000, currency="sek", event_time=None
    ) == "sent"
    assert calls == []
    assert set(graph.payload()["data"][0]["user_data"]) == {
        "fbp", "fbc", "client_ip_address", "client_user_agent",
    }


@pytest.mark.parametrize(
    "answer",
    [
        RuntimeError("database error for person-8a551b22@example.invalid"),
        None,
        {"user_id": USER_ID, "email": "person-8a551b22@example.invalid", "deletion_state": "tombstoned"},
    ],
    ids=["lookup_failed", "no_subject", "tombstoned"],
)
async def test_a_v4_purchase_without_a_usable_account_sends_the_base_keys(
    capi_enabled, monkeypatch, caplog, answer
):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(_owned_order(4))
    orders.install(monkeypatch)
    calls = _subject_lookup(monkeypatch, answer)
    with caplog.at_level(logging.INFO, logger=capi.__name__):
        outcome = await capi.report_purchase_for_order(
            ORDER_ID, amount_cents=13000, currency="sek", event_time=None
        )
    assert outcome == "sent"
    assert calls == [USER_ID]
    assert set(graph.payload()["data"][0]["user_data"]) == {
        "fbp", "fbc", "client_ip_address", "client_user_agent",
    }
    assert "person-8a551b22@example.invalid" not in caplog.text
    if isinstance(answer, BaseException):
        assert "meta_capi_identity_lookup_failed error_type=RuntimeError" in caplog.text


async def test_purchase_without_a_stored_signal_sends_nothing(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {ORDER_ID: {"id": ORDER_ID, "status": "paid", "amount_cents": 1, "currency": "sek", "metadata": {}}}
    )
    orders.install(monkeypatch)
    assert await capi.report_purchase_for_order(
        ORDER_ID,
        amount_cents=1,
        currency="sek",
        event_time=None,
    ) == "no_signal"
    assert graph.requests == []
    assert orders.patches == []


async def test_purchase_failure_keeps_the_keys_for_a_retry(capi_enabled, monkeypatch):
    graph = _Graph(status_code=500, body={"error": {"code": 2}})
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry()},
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.report_purchase_for_order(ORDER_ID, amount_cents=1, currency="sek", event_time=None) == "failed"
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "failed"
    assert stored["attempts"] == 1
    assert stored["fbp"] == FBP
    assert "graph_error" in stored["last_error"]


async def test_purchase_older_than_metas_window_is_expired_and_purged(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry(paid_at=old)},
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.report_purchase_for_order(ORDER_ID, amount_cents=1, currency="sek", event_time=None) == "expired"
    assert graph.requests == []
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "expired"
    assert stored["fbp"] is None and stored["client_ip"] is None


async def test_an_already_sent_purchase_is_never_sent_twice(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry(status="sent")},
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.report_purchase_for_order(
        ORDER_ID,
        amount_cents=1,
        currency="sek",
        event_time=None,
    ) == "already_sent"
    assert graph.requests == []


class _Conn:
    """A psycopg-shaped connection: `transaction()` is the savepoint the
    stamp runs under, so a failing write cannot poison the caller's
    transaction."""

    def __init__(self):
        self.savepoints = 0

    def transaction(self):
        conn = self

        class _Tx:
            async def __aenter__(self_inner):
                conn.savepoints += 1

            async def __aexit__(self_inner, *exc):
                return False

        return _Tx()


async def test_record_paid_order_stamps_settlement_onto_the_signal(capi_enabled, monkeypatch):
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "pending",
                "metadata": {"meta_capi": _pending_entry(paid_at=None, amount_cents=None, currency=None)},
            }
        }
    )
    orders.install(monkeypatch)
    paid_at = datetime(2026, 9, 13, 10, 0, tzinfo=timezone.utc)
    # the caller's snapshot is stale on purpose: the stamp re-reads the row
    stale_snapshot = {"id": ORDER_ID, "metadata": {}}
    conn = _Conn()
    assert await capi.record_paid_order(
        stale_snapshot,
        amount_cents=13000,
        currency="SEK",
        paid_at=paid_at,
        conn=conn,
    ) is True
    assert conn.savepoints == 1
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["paid_at"] == paid_at.isoformat()
    assert stored["amount_cents"] == 13000
    assert stored["currency"] == "sek"
    assert stored["status"] == "pending"
    assert stored["fbp"] == FBP  # keys stay until the worker has sent


async def test_record_paid_order_is_silent_without_a_signal(capi_enabled, monkeypatch):
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {}}})
    orders.install(monkeypatch)
    assert await capi.record_paid_order(orders.rows[ORDER_ID], amount_cents=1, currency="sek", paid_at=None) is False
    assert orders.patches == []


async def test_record_paid_order_never_raises_into_the_settlement(capi_enabled, monkeypatch):
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {"meta_capi": _pending_entry()}}})
    orders.install(monkeypatch)

    async def boom(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(capi.orders_repo, "merge_order_metadata_if_status", boom)
    order = {"id": ORDER_ID}
    assert await capi.record_paid_order(order, amount_cents=1, currency="sek", paid_at=None, conn=_Conn()) is False


async def test_record_paid_order_does_not_revive_a_sent_or_revoked_record(capi_enabled, monkeypatch):
    for terminal in ("sent", "revoked", "expired"):
        orders = _Orders(
            {
                ORDER_ID: {
                    "id": ORDER_ID,
                    "status": "pending",
                    "metadata": {"meta_capi": _pending_entry(status=terminal, fbp=None)},
                }
            }
        )
        orders.install(monkeypatch)
        assert await capi.record_paid_order({"id": ORDER_ID}, amount_cents=1, currency="sek", paid_at=None) is False
        assert orders.patches == []


async def test_the_send_is_claimed_before_anything_leaves(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry()},
            }
        }
    )
    orders.install(monkeypatch)
    await capi.report_purchase_for_order(ORDER_ID, amount_cents=1, currency="sek", event_time=None)
    statuses = [patch["meta_capi"]["status"] for _, patch in orders.patches]
    assert statuses == ["sending", "sent"]
    assert orders.patches[0][1]["meta_capi"]["attempts"] == 1
    assert "claimed_at" in orders.patches[0][1]["meta_capi"]


async def test_a_fresh_claim_by_another_sender_is_respected(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {
                    "meta_capi": _pending_entry(status="sending", claimed_at=datetime.now(timezone.utc).isoformat())
                },
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.report_purchase_for_order(
        ORDER_ID,
        amount_cents=1,
        currency="sek",
        event_time=None,
    ) == "in_flight"
    assert graph.requests == []


async def test_a_stale_claim_from_a_dead_sender_is_retried(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    old = (datetime.now(timezone.utc) - timedelta(seconds=capi.STALE_CLAIM_SECONDS + 60)).isoformat()
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry(status="sending", claimed_at=old)},
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.report_purchase_for_order(ORDER_ID, amount_cents=1, currency="sek", event_time=None) == "sent"
    assert len(graph.requests) == 1


async def test_a_withdrawn_consent_silences_every_unsent_signal(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    other = "0a2a06ab-28d3-58a2-9f76-bf71cec07382"
    sent = "171a435e-90a4-5bc9-b270-3816ce87bbe2"
    orders = _Orders({
        ORDER_ID: {
            "id": ORDER_ID,
            "user_id": "u1",
            "status": "paid",
            "amount_cents": 1,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry()},
        },
        other: {
            "id": other,
            "user_id": "u1",
            "status": "pending",
            "amount_cents": 1,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry(status="failed")},
        },
        sent: {
            "id": sent,
            "user_id": "u1",
            "status": "paid",
            "amount_cents": 1,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry(status="sent", fbp=None)},
        },
        "someone-else": {
            "id": "someone-else",
            "user_id": "u2",
            "status": "paid",
            "amount_cents": 1,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry()},
        },
    })
    orders.install(monkeypatch)
    assert await capi.revoke_signals_for_user("u1") == 2
    for order_id in (ORDER_ID, other):
        stored = orders.rows[order_id]["metadata"]["meta_capi"]
        assert stored["status"] == "revoked"
        assert stored["fbp"] is None and stored["client_ip"] is None and stored["client_user_agent"] is None
    assert orders.rows["someone-else"]["metadata"]["meta_capi"]["status"] == "pending"
    # and the worker now has nothing to send for u1
    assert await capi.retry_pending_purchases() == {"sent": 1}
    assert graph.payload()["data"][0]["event_id"] == "someone-else"


async def test_a_checkout_recreated_without_a_signal_clears_the_earlier_grant(capi_enabled, monkeypatch):
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {"meta_capi": _pending_entry()}}})
    orders.install(monkeypatch)
    assert await capi.clear_signal_on_order(ORDER_ID) is True
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "revoked" and stored["fbp"] is None and stored["client_ip"] is None
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "metadata": {"meta_capi": _pending_entry(status="sent", fbp=None)},
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.clear_signal_on_order(ORDER_ID) is False
    assert orders.patches == []


async def test_stale_unsent_signals_are_purged_whatever_the_order_status(capi_enabled, monkeypatch):
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    fresh = datetime.now(timezone.utc).isoformat()
    abandoned = "aed28a98-cc4a-51be-bc74-732d26048c83"
    orders = _Orders({
        abandoned: {
            "id": abandoned,
            "status": "pending",
            "metadata": {"meta_capi": _pending_entry(captured_at=old, paid_at=None)},
        },
        ORDER_ID: {"id": ORDER_ID, "status": "paid", "metadata": {"meta_capi": _pending_entry(captured_at=fresh)}},
    })
    orders.install(monkeypatch)
    assert await capi.purge_stale_signals() == 1
    stored = orders.rows[abandoned]["metadata"]["meta_capi"]
    assert stored["status"] == "expired" and stored["fbp"] is None and stored["client_ip"] is None
    assert orders.rows[ORDER_ID]["metadata"]["meta_capi"]["status"] == "pending"


async def test_retry_sweep_sends_pending_paid_orders_only(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    other = "0a2a06ab-28d3-58a2-9f76-bf71cec07382"
    orders = _Orders({
        ORDER_ID: {
            "id": ORDER_ID,
            "status": "paid",
            "amount_cents": 13000,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry(status="failed", attempts=1)},
        },
        other: {
            "id": other,
            "status": "pending",
            "amount_cents": 13000,
            "currency": "sek",
            "metadata": {"meta_capi": _pending_entry()},
        },
    })
    orders.install(monkeypatch)
    outcomes = await capi.retry_pending_purchases()
    assert outcomes == {"sent": 1}
    assert len(graph.requests) == 1
    assert graph.payload()["data"][0]["event_id"] == ORDER_ID
    assert orders.rows[ORDER_ID]["metadata"]["meta_capi"]["status"] == "sent"
    assert orders.rows[other]["metadata"]["meta_capi"]["status"] == "pending"


async def test_retry_sweep_gives_up_after_the_attempt_ceiling(capi_enabled, monkeypatch):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(
        {
            ORDER_ID: {
                "id": ORDER_ID,
                "status": "paid",
                "amount_cents": 1,
                "currency": "sek",
                "metadata": {"meta_capi": _pending_entry(status="failed", attempts=capi.MAX_SEND_ATTEMPTS)},
            }
        }
    )
    orders.install(monkeypatch)
    assert await capi.retry_pending_purchases() == {"given_up": 1}
    assert graph.requests == []
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "given_up" and stored["fbp"] is None


# ---------------------------------------------------------------- consent ledger


@pytest.mark.parametrize(
    ("latest", "expected"),
    [
        (None, capi.LEDGER_OPEN),
        ("granted", capi.LEDGER_OPEN),
        ("declined", capi.LEDGER_DECLINED),
    ],
)
async def test_the_ledgers_latest_decision_decides(ledger, latest, expected):
    ledger.latest[USER_ID] = latest
    assert await capi.ledger_state(USER_ID) == expected
    assert ledger.reads == [USER_ID]


async def test_an_unreadable_ledger_is_closed_and_logs_the_error_type_only(ledger, caplog):
    ledger.latest[USER_ID] = RuntimeError(f"database error for {USER_ID}")
    with caplog.at_level(logging.WARNING, logger=capi.__name__):
        assert await capi.ledger_state(USER_ID) == capi.LEDGER_UNREADABLE
    assert "meta_capi_consent_ledger_read_failed error_type=RuntimeError" in caplog.text
    assert USER_ID not in caplog.text


async def test_no_account_means_no_ledger_to_read(ledger):
    assert await capi.ledger_state(None) == capi.LEDGER_OPEN
    assert await capi.ledger_state("  ") == capi.LEDGER_OPEN
    assert ledger.reads == []


async def test_a_declined_ledger_withholds_the_purchase_and_its_identity(
    capi_enabled, monkeypatch, ledger
):
    """Granted on this device at checkout, withdrawn on another before the
    send: the ledger wins. No event, no account lookup, keys nulled now."""
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(_owned_order(4))
    orders.install(monkeypatch)
    calls = _subject_lookup(
        monkeypatch,
        {"user_id": USER_ID, "email": "person-8a551b22@example.invalid", "deletion_state": "active"},
    )
    ledger.latest[USER_ID] = "declined"

    outcome = await capi.report_purchase_for_order(
        ORDER_ID, amount_cents=13000, currency="sek", event_time=None
    )

    assert outcome == "revoked"
    assert graph.requests == []
    assert calls == []  # no identity is even worked out
    assert ledger.reads == [USER_ID]
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "revoked" and stored["revoked_at"]
    for key in ("fbp", "fbc", "client_ip", "client_user_agent"):
        assert stored[key] is None
    assert stored["attempts"] == 0  # never claimed
    # and the next sweep has nothing left to send
    assert await capi.retry_pending_purchases() == {}
    assert graph.requests == []


async def test_a_granted_ledger_sends_the_purchase_as_before(capi_enabled, monkeypatch, ledger):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(_owned_order(4))
    orders.install(monkeypatch)
    calls = _subject_lookup(
        monkeypatch,
        {"user_id": USER_ID, "email": "person-8a551b22@example.invalid", "deletion_state": "active"},
    )
    ledger.latest[USER_ID] = "granted"

    assert await capi.report_purchase_for_order(
        ORDER_ID, amount_cents=13000, currency="sek", event_time=None
    ) == "sent"
    assert calls == [USER_ID]
    user_data = graph.payload()["data"][0]["user_data"]
    assert user_data["em"] == hashlib.sha256(b"person-8a551b22@example.invalid").hexdigest()
    assert user_data["external_id"] == hashlib.sha256(USER_ID.encode()).hexdigest()
    assert orders.rows[ORDER_ID]["metadata"]["meta_capi"]["status"] == "sent"


async def test_an_unreadable_ledger_sends_nothing_and_keeps_the_record_for_a_retry(
    capi_enabled, monkeypatch, ledger
):
    graph = _Graph()
    capi.set_transport_for_tests(graph.transport())
    orders = _Orders(_owned_order(4))
    orders.install(monkeypatch)
    calls = _subject_lookup(monkeypatch, None)
    ledger.latest[USER_ID] = RuntimeError("synthetic ledger outage")

    assert await capi.report_purchase_for_order(
        ORDER_ID, amount_cents=13000, currency="sek", event_time=None
    ) == "ledger_unreadable"
    assert graph.requests == []
    assert calls == []
    assert orders.patches == []
    assert orders.rows[ORDER_ID]["metadata"]["meta_capi"]["status"] == "pending"

    # the next pass, with the ledger back, sends as usual
    ledger.latest[USER_ID] = None
    assert await capi.retry_pending_purchases() == {"sent": 1}
    assert len(graph.requests) == 1


# ---------------------------------------------------------------- storing the signal


def _captured(consent_version: int = 4) -> capi.ConversionSignal:
    signal = capi.capture_signal(
        {"fbp": FBP, "fbc": FBC, "consent_version": consent_version}, _request()
    )
    assert signal is not None
    return signal


@pytest.mark.parametrize("latest", [None, "granted"])
async def test_a_checkout_signal_is_stored_under_an_open_ledger(
    capi_enabled, monkeypatch, ledger, latest
):
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {}}})
    orders.install(monkeypatch)
    ledger.latest[USER_ID] = latest

    assert await capi.attach_signal_to_order(
        order_id=ORDER_ID, user_id=USER_ID, signal=_captured()
    ) is True
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "pending" and stored["fbp"] == FBP
    assert stored["client_ip"] == "203.0.113.7" and stored["consent_version"] == 4
    assert ledger.reads == [USER_ID]


@pytest.mark.parametrize(
    "latest", ["declined", RuntimeError("synthetic ledger outage")], ids=["declined", "unreadable"]
)
async def test_a_closed_ledger_stores_no_new_signal_and_clears_the_earlier_grant(
    capi_enabled, monkeypatch, ledger, latest
):
    earlier = _pending_entry(client_ip="198.51.100.4", paid_at=None)
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {"meta_capi": earlier}}})
    orders.install(monkeypatch)
    ledger.latest[USER_ID] = latest

    assert await capi.attach_signal_to_order(
        order_id=ORDER_ID, user_id=USER_ID, signal=_captured()
    ) is False
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "revoked"
    for key in ("fbp", "fbc", "client_ip", "client_user_agent"):
        assert stored[key] is None
    assert "203.0.113.7" not in json.dumps(orders.patches)  # the new request's IP
    assert FBP not in json.dumps(orders.patches)


async def test_a_closed_ledger_on_a_fresh_order_writes_nothing(capi_enabled, monkeypatch, ledger):
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {}}})
    orders.install(monkeypatch)
    ledger.latest[USER_ID] = "declined"
    assert await capi.attach_signal_to_order(
        order_id=ORDER_ID, user_id=USER_ID, signal=_captured()
    ) is False
    assert orders.patches == []
    assert orders.rows[ORDER_ID]["metadata"] == {}


async def test_nothing_is_stored_on_an_order_while_the_surface_is_disabled(
    capi_disabled, monkeypatch, ledger
):
    orders = _Orders({ORDER_ID: {"id": ORDER_ID, "status": "pending", "metadata": {}}})
    orders.install(monkeypatch)
    signal = capi.capture_signal({"fbp": FBP, "fbc": FBC, "consent_version": 4}, _request())
    assert signal is not None

    assert await capi.attach_signal_to_order(
        order_id=ORDER_ID, user_id=USER_ID, signal=signal
    ) is False
    assert orders.patches == []
    assert orders.rows[ORDER_ID]["metadata"] == {}
    assert ledger.reads == []


async def test_stale_signals_are_purged_while_the_surface_is_disabled(capi_disabled, monkeypatch):
    """Keys stored while sending was on must not outlive Meta's window just
    because it was turned off afterwards."""
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    orders = _Orders({
        ORDER_ID: {
            "id": ORDER_ID,
            "status": "pending",
            "metadata": {"meta_capi": _pending_entry(captured_at=old, paid_at=None)},
        },
    })
    orders.install(monkeypatch)
    assert await capi.purge_stale_signals() == 1
    stored = orders.rows[ORDER_ID]["metadata"]["meta_capi"]
    assert stored["status"] == "expired"
    for key in ("fbp", "fbc", "client_ip", "client_user_agent"):
        assert stored[key] is None


async def test_the_worker_purges_while_the_surface_is_disabled(capi_disabled, monkeypatch):
    from app.repositories import marketing_attribution
    from app.services import meta_capi_worker

    calls: list[str] = []

    async def purge_expired():
        return 0

    async def retry(**kwargs):
        calls.append("retry")
        return {}

    async def purge_stale(**kwargs):
        calls.append("purge")
        return 3

    monkeypatch.setattr(marketing_attribution, "purge_expired", purge_expired)
    monkeypatch.setattr(capi, "retry_pending_purchases", retry)
    monkeypatch.setattr(capi, "purge_stale_signals", purge_stale)
    assert await meta_capi_worker.run_once() == {"purged": 3}
    assert calls == ["purge"]  # nothing may leave, but the keys still go
