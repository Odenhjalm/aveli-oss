from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import json
import socket
import ssl
import threading
import traceback
from unittest.mock import Mock

import httpx
import pytest
import stripe as sdk

from app import stripe_account_guard as guard
from app import stripe_mode


_REAL_HTTPX_CLIENT = httpx.Client
_EXPECTED_ACCOUNT = "acct_example_review"


def _context(label="primary", mode=stripe_mode.StripeMode.live):
    return stripe_mode.StripeContext(
        secret_key="sk_" + mode.value + "_unit_fixture_" + label,
        secret_source="process_owned_unit_fixture",
        mode=mode,
    )


@pytest.fixture(scope="session", autouse=True)
def _database_pool_session():
    yield


@pytest.fixture(autouse=True)
def isolated_account_boundary(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError("This unit module must not contact any network")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(guard.httpx, "Client", deny_network)
    monkeypatch.setattr(guard, "EXPECTED_LIVE_ACCOUNT_ID", _EXPECTED_ACCOUNT)
    monkeypatch.setattr(guard, "_verified", OrderedDict())
    monkeypatch.setattr(guard, "_lock", threading.Lock())


@pytest.fixture
def account_getter(monkeypatch):
    getter = Mock(return_value=_EXPECTED_ACCOUNT)
    monkeypatch.setattr(guard, "_retrieve_account_id", getter)
    return getter


@pytest.fixture
def sdk_requests(monkeypatch):
    """Exercise the installed SDK request builder without opening any socket."""
    requests = []

    class OfflineStripeHTTP(sdk.HTTPClient):
        name = "offline-unit-fixture"

        def request(self, method, url, headers, post_data=None, **kwargs):
            requests.append({
                "method": method, "url": url,
                "headers": dict(headers), "post_data": post_data,
            })
            return json.dumps({"id": "cus_UnitFixture", "object": "customer"}), 200, {}

    monkeypatch.setattr(stripe_mode.stripe, "StripeClient", lambda key, **kwargs: sdk.StripeClient(key, http_client=OfflineStripeHTTP(), **kwargs))
    monkeypatch.setattr(sdk, "api_key", _context("ambient").secret_key)
    return requests


def _mock_transport(monkeypatch, responder):
    requests = []
    client_options = []

    def handler(request):
        requests.append(request)
        return responder(request)

    def client_factory(**kwargs):
        client_options.append(kwargs)
        return _REAL_HTTPX_CLIENT(
            transport=httpx.MockTransport(handler), **kwargs
        )

    monkeypatch.setattr(guard.httpx, "Client", client_factory)
    return requests, client_options


def test_matching_account_pins_verified_key_to_operation_and_preserves_sdk_global(
    monkeypatch, account_getter
):
    context = _context()
    unrelated_global = _context("ambient").secret_key
    monkeypatch.setattr(sdk, "api_key", unrelated_global)
    result = object()
    operation = Mock(return_value=result)

    assert guard.call(context, operation, "resource_fixture", limit=3) is result

    account_getter.assert_called_once_with(context.secret_key)
    operation.assert_called_once_with(
        "resource_fixture", limit=3, api_key=context.secret_key
    )
    assert sdk.api_key == unrelated_global


def test_same_explicit_key_is_allowed(account_getter):
    context = _context()
    operation = Mock()
    guard.call(context, operation, api_key=context.secret_key)
    operation.assert_called_once_with(api_key=context.secret_key)
    account_getter.assert_called_once_with(context.secret_key)


def test_mutating_original_context_during_verification_cannot_retarget_operation(
    monkeypatch
):
    context = _context()
    verified_key = context.secret_key

    def retrieve(key):
        assert key == verified_key
        context.secret_key = _context("changed_mid_verification").secret_key
        context.mode = stripe_mode.StripeMode.test
        return _EXPECTED_ACCOUNT

    monkeypatch.setattr(guard, "_retrieve_account_id", retrieve)
    operation = Mock()

    guard.call(context, operation)

    operation.assert_called_once_with(api_key=verified_key)


def test_wrong_account_blocks_operation_and_is_not_cached(account_getter, caplog):
    context = _context()
    account_getter.return_value = "acct_fixture_513cacf82c4e"
    operation = Mock()

    for _ in range(2):
        with pytest.raises(guard.StripeAccountVerificationError) as caught:
            guard.call(context, operation)
        assert caught.value.code == "stripe_account_mismatch"
        assert context.secret_key not in str(caught.value)
        assert "acct_fixture_513cacf82c4e" not in str(caught.value)

    operation.assert_not_called()
    assert account_getter.call_count == 2
    assert "account_mismatch" in caplog.text
    assert context.secret_key not in caplog.text
    assert "acct_fixture_513cacf82c4e" not in caplog.text


def test_unavailable_account_fails_closed_then_retries(account_getter):
    context = _context()
    operation = Mock(return_value="operation_completed")
    account_getter.side_effect = [
        guard.StripeAccountVerificationError("stripe_account_unverified"),
        _EXPECTED_ACCOUNT,
    ]

    with pytest.raises(guard.StripeAccountVerificationError):
        guard.call(context, operation)
    operation.assert_not_called()

    assert guard.call(context, operation) == "operation_completed"
    assert account_getter.call_count == 2
    operation.assert_called_once_with(api_key=context.secret_key)


def test_positive_identity_cache_survives_later_account_get_outage(account_getter):
    context = _context()
    operation = Mock()
    assert guard.ensure_expected_account(context) == _EXPECTED_ACCOUNT
    account_getter.side_effect = AssertionError("Account GET must not run again")

    guard.call(context, operation)
    guard.call(context, operation)

    account_getter.assert_called_once_with(context.secret_key)
    assert operation.call_count == 2
    assert all(
        call.kwargs["api_key"] == context.secret_key
        for call in operation.call_args_list
    )


def test_rotated_key_cannot_borrow_prior_positive_evidence(account_getter):
    first, rotated = _context("first"), _context("rotated")
    assert guard.ensure_expected_account(first) == _EXPECTED_ACCOUNT
    account_getter.return_value = "acct_fixture_513cacf82c4e"
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(rotated, operation)

    assert caught.value.code == "stripe_account_mismatch"
    operation.assert_not_called()
    assert [call.args[0] for call in account_getter.call_args_list] == [
        first.secret_key, rotated.secret_key
    ]
    assert guard.ensure_expected_account(first) == _EXPECTED_ACCOUNT
    assert account_getter.call_count == 2


def test_changed_expected_account_requires_new_evidence(monkeypatch, account_getter):
    context = _context()
    assert guard.ensure_expected_account(context) == _EXPECTED_ACCOUNT
    monkeypatch.setattr(guard, "EXPECTED_LIVE_ACCOUNT_ID", "acct_NewUnitPin")
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(context, operation)

    assert caught.value.code == "stripe_account_mismatch"
    assert account_getter.call_count == 2
    operation.assert_not_called()


def test_cached_live_context_cannot_be_reused_as_test_mode(account_getter):
    live = _context()
    guard.ensure_expected_account(live)
    wrong_mode = stripe_mode.StripeContext(
        live.secret_key, live.secret_source, stripe_mode.StripeMode.test
    )
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(wrong_mode, operation)

    assert caught.value.code == "stripe_account_mode_mismatch"
    operation.assert_not_called()
    account_getter.assert_called_once_with(live.secret_key)


def test_parallel_first_operations_share_one_account_get(monkeypatch):
    context = _context()
    starters = threading.Barrier(8)
    entered_get = threading.Event()
    release_get = threading.Event()

    def retrieve(key):
        assert key == context.secret_key
        entered_get.set()
        assert release_get.wait(timeout=5)
        return _EXPECTED_ACCOUNT

    getter = Mock(side_effect=retrieve)
    monkeypatch.setattr(guard, "_retrieve_account_id", getter)
    operation = Mock(return_value="verified_operation")

    def worker():
        starters.wait(timeout=5)
        return guard.call(context, operation)

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(worker) for _ in range(8)]
        try:
            assert entered_get.wait(timeout=5)
        finally:
            release_get.set()
        assert [future.result(timeout=5) for future in futures] == [
            "verified_operation"
        ] * 8

    getter.assert_called_once_with(context.secret_key)
    assert operation.call_count == 8
    assert all(
        call.kwargs["api_key"] == context.secret_key
        for call in operation.call_args_list
    )


def test_test_mode_has_no_live_account_dependency(account_getter):
    context = _context(mode=stripe_mode.StripeMode.test)
    operation = Mock(return_value="sandbox_result")

    assert guard.ensure_expected_account(context) is None
    assert guard.call(context, operation) == "sandbox_result"

    account_getter.assert_not_called()
    operation.assert_called_once_with(api_key=context.secret_key)


@pytest.mark.parametrize(
    ("key_mode", "declared_mode"),
    [("test", stripe_mode.StripeMode.live), ("live", stripe_mode.StripeMode.test)],
)
def test_key_prefix_must_match_declared_mode(account_getter, key_mode, declared_mode):
    context = stripe_mode.StripeContext(
        "sk_" + key_mode + "_unit_fixture", "unit_fixture", declared_mode
    )
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(context, operation)

    assert caught.value.code == "stripe_account_mode_mismatch"
    account_getter.assert_not_called()
    operation.assert_not_called()


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"api_key": "different_unit_key"}, "stripe_account_key_override"),
        ({"stripe_account": "acct_fixture_0450dc871483"}, "stripe_account_routing_override"),
        ({"on_behalf_of": "acct_fixture_0450dc871483"}, "stripe_account_routing_override"),
        ({"transfer_data": {"destination": "acct_fixture_0450dc871483"}}, "stripe_account_routing_override"),
    ],
)
def test_caller_cannot_override_key_or_account_routing(account_getter, overrides, code):
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(_context(), operation, **overrides)

    assert caught.value.code == code
    account_getter.assert_not_called()
    operation.assert_not_called()


@pytest.mark.parametrize("headers", [
    {"Authorization": "Bearer different_unit_fixture"},
    {"authorization": "Bearer different_unit_fixture"},
    {"Stripe-Account": "acct_fixture_0450dc871483"},
    {"X-Custom": "unsupported_unit_header"},
])
@pytest.mark.parametrize("already_verified", [False, True])
def test_sdk_header_overrides_never_reach_transport(
    account_getter, sdk_requests, headers, already_verified
):
    context = _context()
    if already_verified:
        guard.ensure_expected_account(context)
        account_getter.reset_mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(context, stripe_mode.stripe.Customer.create, headers=headers)

    assert caught.value.code == "stripe_account_headers_override"
    account_getter.assert_not_called()
    assert sdk_requests == []


@pytest.mark.parametrize("headers", [None, {}])
@pytest.mark.parametrize("operation_name", ["create", "retrieve", "modify"])
def test_sdk_operations_with_empty_headers_send_exact_verified_key(
    account_getter, sdk_requests, headers, operation_name
):
    context = _context()
    operation = getattr(stripe_mode.stripe.Customer, operation_name)
    args = () if operation_name == "create" else ("cus_UnitFixture",)

    result = guard.call(context, operation, *args, headers=headers)

    assert result['id'] == "cus_UnitFixture"
    account_getter.assert_called_once_with(context.secret_key)
    assert len(sdk_requests) == 1
    request = sdk_requests[0]
    assert request["headers"]["Authorization"] == "Bearer " + context.secret_key
    assert "Stripe-Account" not in request["headers"]
    assert request["url"].startswith("https://api.stripe.com/v1/customers")


def test_account_transport_uses_exact_origin_key_and_no_redirects_or_proxies(monkeypatch):
    context = _context()
    requests, options = _mock_transport(
        monkeypatch,
        lambda request: httpx.Response(200, json={"id": _EXPECTED_ACCOUNT}),
    )

    assert guard._retrieve_account_id(context.secret_key) == _EXPECTED_ACCOUNT

    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert str(requests[0].url) == "https://api.stripe.com/v1/account"
    assert requests[0].headers["Authorization"] == "Bearer " + context.secret_key
    assert "Stripe-Account" not in requests[0].headers
    assert options[0]["follow_redirects"] is False
    assert options[0]["trust_env"] is False
    assert isinstance(options[0]["verify"], ssl.SSLContext)
    assert options[0]["verify"].verify_mode == ssl.CERT_REQUIRED
    assert options[0]["verify"].check_hostname is True
    assert options[0]["timeout"].connect <= 2.0
    assert options[0]["timeout"].read <= 5.0


@pytest.mark.parametrize("status", [302, 401, 403, 429, 500])
def test_non_200_identity_response_fails_without_following_redirect(monkeypatch, status):
    requests, _ = _mock_transport(
        monkeypatch,
        lambda request: httpx.Response(
            status,
            headers={"Location": "https://must-not-contact.example.test/account"},
            json={"id": _EXPECTED_ACCOUNT},
        ),
    )
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(_context(), operation)

    assert caught.value.code == "stripe_account_unverified"
    assert len(requests) == 1
    operation.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [b"not-json", b"[]", b"null", b"{}", b'{"id":null}',
     b'{"id":123}', b'{"id":"acct_bad value"}', b'{"id":"cus_example_other"}'],
)
def test_malformed_identity_response_cannot_authorize_operation(monkeypatch, body):
    _mock_transport(monkeypatch, lambda request: httpx.Response(200, content=body))
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(_context(), operation)

    assert caught.value.code == "stripe_account_unverified"
    operation.assert_not_called()


def test_oversized_identity_response_is_rejected_before_authorizing(monkeypatch):
    body = json.dumps({"id": _EXPECTED_ACCOUNT, "padding": "x" * 1000}).encode()
    monkeypatch.setattr(guard, "_MAX_RESPONSE_BYTES", 128)
    _mock_transport(monkeypatch, lambda request: httpx.Response(200, content=body))
    operation = Mock()

    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(_context(), operation)

    assert caught.value.code == "stripe_account_unverified"
    operation.assert_not_called()


def test_transport_errors_do_not_disclose_raw_exception_or_key(monkeypatch, caplog):
    context = _context()
    raw_marker = "private_provider_response_marker"

    def failing_request(request):
        raise httpx.ReadTimeout(raw_marker + " " + context.secret_key)

    _mock_transport(monkeypatch, failing_request)
    operation = Mock()
    with pytest.raises(guard.StripeAccountVerificationError) as caught:
        guard.call(context, operation)

    rendered = "".join(traceback.format_exception(caught.value))
    assert caught.value.code == "stripe_account_unverified"
    assert context.secret_key not in rendered + caplog.text
    assert raw_marker not in rendered + caplog.text
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True
    operation.assert_not_called()


def test_warmup_failure_logs_only_safe_status_and_remains_retryable(
    monkeypatch, account_getter, caplog
):
    context = _context()
    monkeypatch.setattr(stripe_mode, "resolve_stripe_context", lambda: context)
    account_getter.side_effect = [
        guard.StripeAccountVerificationError("stripe_account_unverified"),
        _EXPECTED_ACCOUNT,
    ]

    guard.warm_account_verification()
    assert "warmup_unverified" in caplog.text
    assert context.secret_key not in caplog.text
    assert guard.ensure_expected_account(context) == _EXPECTED_ACCOUNT
    assert account_getter.call_count == 2


def test_warmup_configuration_error_does_not_leak_its_exception(monkeypatch, caplog):
    context = _context()
    raw_marker = "private_configuration_marker"
    monkeypatch.setattr(
        stripe_mode,
        "resolve_stripe_context",
        Mock(side_effect=stripe_mode.StripeConfigurationError(
            raw_marker + " " + context.secret_key
        )),
    )

    guard.warm_account_verification()

    assert "warmup_unverified" in caplog.text
    assert raw_marker not in caplog.text
    assert context.secret_key not in caplog.text


def test_context_and_webhook_resolution_remain_pure_after_failed_warmup(
    monkeypatch, account_getter
):
    context = _context()
    monkeypatch.setattr(stripe_mode, "_resolve_requested_mode", lambda: context.mode)
    monkeypatch.setattr(
        stripe_mode, "_resolve_secret_key",
        lambda mode: (context.secret_key, context.secret_source),
    )
    monkeypatch.setattr(stripe_mode.settings, "stripe_webhook_secret", "unit_webhook_secret")
    monkeypatch.setattr(stripe_mode.settings, "stripe_billing_webhook_secret", "unit_billing_secret")
    account_getter.side_effect = guard.StripeAccountVerificationError("stripe_account_unverified")
    guard.warm_account_verification()
    account_getter.reset_mock()

    resolved = stripe_mode.resolve_stripe_context()
    assert resolved == context
    assert stripe_mode.resolve_webhook_secret("checkout", resolved) == (
        "unit_webhook_secret", "STRIPE_WEBHOOK_SECRET"
    )
    assert stripe_mode.resolve_webhook_secret("billing", resolved) == (
        "unit_billing_secret", "STRIPE_BILLING_WEBHOOK_SECRET"
    )
    account_getter.assert_not_called()
