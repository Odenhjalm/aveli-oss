
from __future__ import annotations

import asyncio
import json
import logging
import runpy
import warnings
from datetime import datetime, timezone
from typing import Any, Callable
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import sentry_sdk
import sentry_sdk.integrations as sentry_integrations
from sentry_sdk.integrations.logging import DEFAULT_EVENT_LEVEL, LoggingIntegration
from sentry_sdk.transport import Transport

from app import config as app_config
from app import logging_utils
from app import main as app_main
from app.services import (
    course_drip_worker,
    email_service,
    media_transcode_worker,
    mvp_worker,
    storage_service,
)
from app.services import intro_enrollment_origin_invariant as invariant


SYNTHETIC_DSN = "https://public@sentry.example.invalid/1"
ENVIRONMENT_KEYS = ("APP_ENV", "ENVIRONMENT", "ENV")


def _record_sentry_init(monkeypatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_init(*args: Any, **kwargs: Any) -> None:
        assert not args
        calls.append(kwargs)

    monkeypatch.setattr(sentry_sdk, "init", fake_init)
    return calls


def _outside_test_process(
    monkeypatch,
    *,
    dsn: str | None,
    traces_sample_rate: float = 0.25,
) -> None:
    """Run both entry points with the same settings outside the test process."""
    monkeypatch.setattr(app_main, "backend_test_process_active", lambda: False)
    monkeypatch.setattr(mvp_worker, "backend_test_process_active", lambda: False)
    monkeypatch.setattr(app_config.settings, "sentry_dsn", dsn)
    monkeypatch.setattr(
        app_config.settings, "sentry_traces_sample_rate", traces_sample_rate
    )


def _set_environment(monkeypatch, environ: dict[str, str]) -> None:
    for key in ENVIRONMENT_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)


def _worker_init_kwargs(monkeypatch) -> dict[str, Any]:
    calls = _record_sentry_init(monkeypatch)
    _outside_test_process(monkeypatch, dsn=SYNTHETIC_DSN)
    _set_environment(monkeypatch, {"APP_ENV": "production"})
    mvp_worker.setup_sentry()
    assert len(calls) == 1
    return calls[0]


@pytest.mark.parametrize(
    ("environ", "expected_environment"),
    [
        ({"APP_ENV": "production", "ENVIRONMENT": "staging"}, "production"),
        ({"ENVIRONMENT": "staging", "ENV": "preview"}, "staging"),
        ({"ENV": "preview"}, "preview"),
        ({}, None),
    ],
)
def test_the_worker_inits_sentry_with_the_app_process_config(
    monkeypatch, environ, expected_environment
) -> None:
    calls = _record_sentry_init(monkeypatch)
    _outside_test_process(monkeypatch, dsn=SYNTHETIC_DSN)
    _set_environment(monkeypatch, environ)

    app_main.setup_sentry()
    mvp_worker.setup_sentry()

    assert len(calls) == 2
    app_kwargs, worker_kwargs = calls
    assert worker_kwargs["dsn"] == SYNTHETIC_DSN
    assert worker_kwargs["environment"] == expected_environment
    assert worker_kwargs["traces_sample_rate"] == 0.25
    assert worker_kwargs["include_local_variables"] is False
    # Compare configuration values apart from integration-specific settings.
    assert {
        key: value for key, value in worker_kwargs.items() if key != "integrations"
    } == {key: value for key, value in app_kwargs.items() if key != "integrations"}

    # Use the SDK logging defaults for the app and the same event threshold for the worker.
    assert not any(
        isinstance(integration, LoggingIntegration)
        for integration in app_kwargs["integrations"]
    )
    assert "default_integrations" not in app_kwargs
    (worker_logging,) = worker_kwargs["integrations"]
    assert type(worker_logging) is LoggingIntegration
    assert worker_logging._breadcrumb_handler is None
    assert worker_logging._handler is not None
    assert worker_logging._handler.level == DEFAULT_EVENT_LEVEL == logging.ERROR


@pytest.mark.parametrize("dsn", [None, ""])
def test_without_a_dsn_the_worker_init_is_a_no_op(monkeypatch, dsn) -> None:
    calls = _record_sentry_init(monkeypatch)
    _outside_test_process(monkeypatch, dsn=dsn)

    mvp_worker.setup_sentry()

    assert calls == []


def test_the_worker_refuses_sentry_in_a_test_process_before_settings(
    monkeypatch,
) -> None:
    class SettingsProbe:
        @property
        def sentry_dsn(self) -> str:
            raise AssertionError(
                "Sentry DSN must not be read in a backend test process"
            )

    def fail_init(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Sentry SDK must not initialize in a backend test process")

    monkeypatch.setattr(mvp_worker, "settings", SettingsProbe())
    monkeypatch.setattr(sentry_sdk, "init", fail_init)

    assert mvp_worker.backend_test_process_active() is True
    mvp_worker.setup_sentry()


def test_the_worker_entrypoint_inits_sentry_after_logging(monkeypatch) -> None:
    """Execute the worker module as __main__ to match the normal entry point."""
    steps: list[str] = []

    def fake_init(*args: Any, **kwargs: Any) -> None:
        steps.append("sentry")
        assert kwargs["dsn"] == SYNTHETIC_DSN

    def fake_run(coroutine: Any) -> None:
        steps.append("run")
        coroutine.close()

    monkeypatch.setattr(sentry_sdk, "init", fake_init)
    monkeypatch.setattr(logging_utils, "setup_logging", lambda: steps.append("logging"))
    monkeypatch.setattr(asyncio, "run", fake_run)
    # Reload the guard from configuration in a fresh module namespace.
    monkeypatch.setattr(app_config, "backend_test_process_active", lambda: False)
    monkeypatch.setattr(app_config.settings, "sentry_dsn", SYNTHETIC_DSN)

    with warnings.catch_warnings():
        # The warning about importing the module again is expected.
        warnings.simplefilter("ignore", RuntimeWarning)
        runpy.run_module("app.services.mvp_worker", run_name="__main__")

    assert steps == ["logging", "sentry", "run"]


class _CollectingTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []

    def capture_event(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def capture_envelope(self, envelope: Any) -> None:
        event = envelope.get_event()
        if event is not None:
            self.events.append(event)


def _violated_report(stray_enrollment_id: str) -> dict[str, Any]:
    return invariant.build_report(
        sd_rows=[(stray_enrollment_id, True, False)],
        i1_row=(0, ""),
        t_row=(0, 0),
        g_rows=list(invariant.EXPECTED_FUNCTION_SOURCE_MD5.items()),
    )


def _events_under(
    monkeypatch, init_kwargs: dict[str, Any], emit: Callable[[], None]
) -> list[dict[str, Any]]:
    """Capture emitted events under a client configured with init_kwargs."""
    monkeypatch.setattr(logging.Logger, "callHandlers", logging.Logger.callHandlers)
    monkeypatch.setattr(sentry_integrations, "_processed_integrations", set())
    monkeypatch.setattr(sentry_integrations, "_installed_integrations", set())
    transport = _CollectingTransport()
    client = sentry_sdk.Client(
        **init_kwargs,
        transport=transport,
        default_integrations=False,
        auto_enabling_integrations=False,
    )
    try:
        with sentry_sdk.Hub(client):
            emit()
    finally:
        client.close()
    return transport.events


class _UnlockDebtCursor:
    """Return enrollments with pending work after the drip sweep."""

    def __init__(self, rows: list[tuple[str, int]]) -> None:
        self._rows = rows

    async def execute(self, _query: str, _params: Any) -> None:
        return None

    async def fetchall(self) -> list[tuple[str, int, int]]:
        accepted = course_drip_worker.ACCEPTED_HISTORICAL_UNLOCK_DEBT_ENROLLMENT_IDS
        return [(identity, count, 0 if identity in accepted else count)
                for identity, count in self._rows]


def _emit_the_drip_run_tail(
    unlock_debt: dict[str, Any], report: dict[str, Any]
) -> None:
    """Return the final three log records from course_drip_worker.run_once."""
    course_drip_worker.logger.info(
        "COURSE_DRIP_WORKER_RUN_SUMMARY",
        extra={
            "advanced_enrollments": 0,
            "intro_transition_reconciliation": None,
            "drip_sweep": None,
            **unlock_debt,
            "intro_origin_invariant_ok": report["ok"],
            "intro_origin_coverage_gap_rows": report["coverage_gap_rows"],
            "intro_origin_coverage_gap_accounts": report["coverage_gap_accounts"],
        },
    )
    course_drip_worker.logger.warning(
        "COURSE_DRIP_WORKER_UNLOCK_DEBT",
        extra={
            "unlock_debt_enrollments": unlock_debt["unlock_debt_enrollments"],
            "unlock_debt_lessons": unlock_debt["unlock_debt_lessons"],
            "unlock_debt_enrollment_ids": unlock_debt["unlock_debt_enrollment_ids"],
            "advanced_enrollments": 0,
        },
    )
    course_drip_worker.logger.error(
        invariant.LOG_EVENT_VIOLATION,
        extra=invariant.log_fields(report),
    )


@pytest.mark.parametrize(
    "sdk_default_logging", [False, True], ids=["worker", "sdk-default-control"]
)
def test_the_origin_alarm_becomes_an_event_without_the_drip_workers_ids(
    monkeypatch, caplog, sdk_default_logging
) -> None:
    """Forward the alert without identifiers from earlier log records."""
    worker_kwargs = _worker_init_kwargs(monkeypatch)
    init_kwargs = (
        {**worker_kwargs, "integrations": [LoggingIntegration()]}
        if sdk_default_logging
        else worker_kwargs
    )
    debt_id = str(uuid4())
    stray = str(uuid4())
    unlock_debt = asyncio.run(
        course_drip_worker._read_unlock_debt(
            _UnlockDebtCursor([(debt_id, 2)]),
            evaluated_at=datetime.now(timezone.utc),
        )
    )
    assert unlock_debt["unlock_debt_enrollment_ids"] == [debt_id]
    report = _violated_report(stray)
    assert report["ok"] is False

    with caplog.at_level(logging.INFO):
        events = _events_under(
            monkeypatch,
            init_kwargs,
            lambda: _emit_the_drip_run_tail(unlock_debt, report),
        )

    # Confirm that the earlier records contained the identifier.
    summary = next(
        record
        for record in caplog.records
        if record.getMessage() == "COURSE_DRIP_WORKER_RUN_SUMMARY"
    )
    assert summary.levelno == logging.INFO
    assert summary.unlock_debt_enrollment_ids == [debt_id]

    assert len(events) == 1
    event = events[0]
    assert event["level"] == "error"
    assert event["logger"] == course_drip_worker.__name__
    assert event["logentry"]["message"] == invariant.LOG_EVENT_VIOLATION
    assert event["environment"] == "production"
    assert event["extra"]["intro_origin_failed_checks"] == ["S"]
    assert event["extra"]["intro_origin_s_count"] == 1
    assert event["extra"]["intro_origin_unexpected_md5"] == invariant.md5_of_ids(
        [stray]
    )
    serialized = json.dumps(event, default=str)
    assert stray not in serialized
    crumbs = [
        crumb["message"] for crumb in event.get("breadcrumbs", {}).get("values", [])
    ]
    if sdk_default_logging:
        assert crumbs == [
            "COURSE_DRIP_WORKER_RUN_SUMMARY",
            "COURSE_DRIP_WORKER_UNLOCK_DEBT",
        ]
        assert debt_id in serialized
    else:
        assert crumbs == []
        assert debt_id not in serialized


def test_unexpected_unlock_debt_reaches_sentry_without_any_enrollment_id(
    monkeypatch, caplog
) -> None:
    """Report unexpected pending work using counts and digests only."""
    worker_kwargs = _worker_init_kwargs(monkeypatch)
    accepted = sorted(course_drip_worker.ACCEPTED_HISTORICAL_UNLOCK_DEBT_ENROLLMENT_IDS)
    stray = str(uuid4())

    def _debt(rows: list[tuple[str, int]]) -> dict[str, Any]:
        return asyncio.run(
            course_drip_worker._read_unlock_debt(
                _UnlockDebtCursor(rows), evaluated_at=datetime.now(timezone.utc)
            )
        )

    accepted_only = _debt([(accepted[0], 17), (accepted[1], 22), (accepted[2], 13)])
    with_stray = _debt([(accepted[0], 17), (stray, 2)])

    def _emit_both() -> None:
        course_drip_worker._log_unlock_debt(accepted_only, advanced_enrollments=0)
        course_drip_worker._log_unlock_debt(with_stray, advanced_enrollments=0)

    with caplog.at_level(logging.INFO):
        events = _events_under(monkeypatch, worker_kwargs, _emit_both)

    levels = [
        record.levelno
        for record in caplog.records
        if record.getMessage() == "COURSE_DRIP_WORKER_UNLOCK_DEBT"
    ]
    assert levels == [logging.WARNING, logging.ERROR]
    # The warning (accepted debt only) is no event; the error is exactly one.
    assert len(events) == 1
    event = events[0]
    assert event["level"] == "error"
    assert event["logentry"]["message"] == "COURSE_DRIP_WORKER_UNLOCK_DEBT"
    assert event["extra"]["unlock_debt_unexpected_enrollments"] == 1
    assert event["extra"]["unlock_debt_unexpected_md5"] == invariant.md5_of_ids([stray])
    serialized = json.dumps(event, default=str)
    assert stray not in serialized
    assert all(enrollment_id not in serialized for enrollment_id in accepted)


def _storage_failure(monkeypatch) -> tuple[Callable[[], None], list[str]]:
    """Simulate storage failure during transcoding and record the error."""
    service_role_key = f"fake-service-role-{uuid4().hex}"

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    class RefusingClient(httpx.AsyncClient):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(transport=httpx.MockTransport(refuse), **kwargs)

    monkeypatch.setattr(storage_service.httpx, "AsyncClient", RefusingClient)
    storage = storage_service.StorageService(
        supabase_url="https://storage.example.invalid",
        service_role_key=service_role_key,
    )
    media_id = str(uuid4())

    async def fail_and_log() -> None:
        try:
            await storage.get_presigned_url(f"media/{media_id}.mp4", 60)
        except storage_service.StorageServiceError as exc:
            media_transcode_worker.logger.exception(
                "Media transcode failed for %s: %s", media_id, exc
            )

    return (lambda: asyncio.run(fail_and_log())), [service_role_key]


def _email_failure(monkeypatch) -> tuple[Callable[[], None], list[str]]:
    """Simulate an unavailable email provider and capture the service error."""
    address = f"elev-{uuid4().hex[:8]}@example.invalid"
    unsubscribe_token = f"fake-unsubscribe-{uuid4().hex}"
    monkeypatch.setattr(app_config.settings, "resend_api_key", "re_fake_key")
    monkeypatch.setattr(app_config.settings, "email_from", "brev@example.invalid")

    monkeypatch.setattr(email_service.email_opt_out, "is_suppressed", AsyncMock(return_value=False))
    monkeypatch.setattr(
        email_service.email_opt_out, "unsubscribe_url",
        lambda _: f"https://app.example.invalid/avregistrera?t={unsubscribe_token}",
    )

    def refuse(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        raise RuntimeError("resend unavailable")

    monkeypatch.setattr(email_service, "_send_resend_message", refuse)

    async def fail() -> None:
        with pytest.raises(email_service.EmailDeliveryError):
            await email_service.send_email(
                address,
                "Din nästa lektion",
                text_body="Hej",
            )

    return (lambda: asyncio.run(fail())), [address, unsubscribe_token]


@pytest.mark.parametrize(
    "scenario", [_storage_failure, _email_failure], ids=["storage", "email"]
)
@pytest.mark.parametrize(
    "sdk_default_locals", [False, True], ids=["worker", "sdk-default-control"]
)
def test_a_logged_failure_carries_no_key_or_address_from_the_frames(
    monkeypatch, scenario, sdk_default_locals
) -> None:
    """Forward the exception and stack trace without local variables."""
    worker_kwargs = _worker_init_kwargs(monkeypatch)
    init_kwargs = (
        {**worker_kwargs, "include_local_variables": True}
        if sdk_default_locals
        else worker_kwargs
    )
    emit, secrets = scenario(monkeypatch)

    events = _events_under(monkeypatch, init_kwargs, emit)

    assert len(events) == 1
    event = events[0]
    assert event["level"] == "error"
    assert event["exception"]["values"]
    serialized = json.dumps(event, default=str)
    for secret in secrets:
        assert (secret in serialized) is sdk_default_locals
