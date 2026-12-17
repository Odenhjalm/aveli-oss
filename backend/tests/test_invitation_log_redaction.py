from __future__ import annotations

import json
import logging
import io
import sys

import pytest

from app.observability import log_buffer
from app import logging_utils


@pytest.mark.parametrize("target", [
    "/invitations/synthetic-path-code/entry",
    "/invite/synthetic-path-code",
    "https://app.example.test/#/invite/synthetic-path-code",
    "https://api.example.test/invitations/synthetic-path-code/entry?safe=keep&token=synthetic-query-code",
    "/api/communication/email-unsubscribe?t=synthetic-path-code",
    "https://app.example.test/api/communication/email-unsubscribe?safe=keep&t=synthetic-path-code",
])
def test_operational_handler_redacts_invitation_paths_in_access_message_and_fields(target):
    record = logging.LogRecord(
        "synthetic.invitation.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/1.1" %d', ("127.0.0.1", "GET", target, 200), None,
    )
    record.request_target = target
    log_buffer.clear_events()
    try:
        log_buffer.get_event_buffer_handler().handle(record)
        events = log_buffer.list_events(logger_names=[record.name])
        serialized = json.dumps(events)
        assert len(events) == 1
        assert "synthetic-path-code" not in serialized
        assert "synthetic-query-code" not in serialized
        assert "REDACTED" in serialized
        if "safe=keep" in target:
            assert "safe=keep" in serialized
    finally:
        log_buffer.clear_events()


def test_invitation_id_accept_path_is_not_mistaken_for_a_bearer_code():
    path = "/auth/invitations/00000000-0000-4000-8000-000000000001/accept"
    assert log_buffer.sanitize_string(path) == path


def test_path_redaction_keeps_existing_query_bearer_and_email_redaction():
    value = (
        "https://api.example.test/invitations/synthetic-path-code/entry"
        "?safe=keep&access_token=synthetic-query-code "
        "Bearer synthetic.bearer.fixture learner@example.test"
    )
    sanitized = log_buffer.sanitize_string(value)
    assert all(raw not in sanitized for raw in (
        "synthetic-path-code", "synthetic-query-code", "synthetic.bearer.fixture", "learner@example.test"
    ))
    assert "/invitations/[REDACTED]/entry" in sanitized
    assert "safe=keep" in sanitized


def test_json_console_redacts_recognized_paths_in_message_exception_and_nested_context():
    path = "/invite/synthetic-console-code"
    try:
        raise RuntimeError(f"Synthetic failure at {path}")
    except RuntimeError:
        exc_info = sys.exc_info()
    record = logging.LogRecord("synthetic.console", logging.ERROR, __file__, 1,
                               "Request %s", (path,), exc_info)
    record.extra_context = {"nested": [{"path": path, "count": 3}], "subject_id": "fixture-id"}
    output = logging_utils.JSONFormatter().format(record)
    assert "synthetic-console-code" not in output
    payload = json.loads(output)
    assert payload["level"] == "ERROR" and payload["logger"] == "synthetic.console"
    assert payload["context"]["extra_context"]["nested"][0] == {"path": "/invite/[REDACTED]", "count": 3}
    assert payload["context"]["extra_context"]["subject_id"] == "fixture-id"
    assert "/invite/[REDACTED]" in payload["exc_info"]


def test_uvicorn_access_filter_preserves_formatter_args_for_all_direct_handlers(monkeypatch):
    from uvicorn.logging import AccessFormatter

    logger = logging.getLogger("uvicorn.access")
    access_stream, json_stream = io.StringIO(), io.StringIO()
    access_handler = logging.StreamHandler(access_stream)
    access_handler.setFormatter(AccessFormatter(
        fmt='%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False
    ))
    json_handler = logging.StreamHandler(json_stream)
    json_handler.setFormatter(logging_utils.JSONFormatter())
    monkeypatch.setattr(logger, "handlers", [access_handler, json_handler, log_buffer.get_event_buffer_handler()])
    monkeypatch.setattr(logger, "filters", [])
    monkeypatch.setattr(logger, "level", logging.INFO)
    monkeypatch.setattr(logger, "propagate", False)
    monkeypatch.setattr(logger, "disabled", False)
    monkeypatch.setattr(logging_utils, "dictConfig", lambda config: None)
    logging_utils.setup_logging()
    logging_utils.setup_logging()
    assert sum(isinstance(item, logging_utils.InvitationPathLogFilter) for item in logger.filters) == 1
    log_buffer.clear_events()
    try:
        logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1111", "GET",
                    "https://api.example.test/invitations/synthetic-access-code/entry?safe=keep", "1.1", 200)
        outputs = [access_stream.getvalue(), json_stream.getvalue(),
                   json.dumps(log_buffer.list_events(logger_names=["uvicorn.access"]))]
        assert all(output and "synthetic-access-code" not in output for output in outputs)
        assert all("safe=keep" in output and "REDACTED" in output for output in outputs)
        assert "HTTP/1.1" in outputs[0] and "200" in outputs[0]
    finally:
        log_buffer.clear_events()


def test_access_filter_also_preserves_mapping_format_arguments():
    record = logging.LogRecord(
        "synthetic.mapping",
        logging.INFO,
        __file__,
        1,
        "%(request)s %(count)d",
        ({"request": "/invite/synthetic-mapping-code", "count": 2},),
        None,
    )
    assert logging_utils.InvitationPathLogFilter().filter(record)
    assert record.getMessage() == "/invite/[REDACTED] 2"


def test_intro_email_unsubscribe_token_is_redacted_in_the_access_record():
    target = "/api/communication/email-unsubscribe?t=" + "0" * 32 + ".synthetic-mac-code"
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1111", "POST", target, "1.1", 200), None,
    )
    assert logging_utils.InvitationPathLogFilter().filter(record)
    message = record.getMessage()
    assert "synthetic-mac-code" not in message
    assert '"POST /api/communication/email-unsubscribe?t=[REDACTED] HTTP/1.1" 200' in message
    assert log_buffer.sanitize_string(
        "/api/communication/email-unsubscribe?x=1&t=synthetic-mac-code&y=2"
    ) == "/api/communication/email-unsubscribe?x=1&t=[REDACTED]&y=2"
    # Other `t` parameters are left alone.
    assert log_buffer.sanitize_string("/api/other?t=keep") == "/api/other?t=keep"

@pytest.mark.parametrize("target", [
    "/operator/practice/quality/raw-private-quality",
    "/operator/practice/quality?cursor=raw-private-quality",
    "/operator/practice/quality/raw-private-quality/extra?cursor=raw-private-cursor",
    "https://example.test/operator%2Fpractice%2F%71uality/raw-private-quality",
])
def test_private_quality_targets_stay_out_of_access_log_buffer_and_policy(target):
    from app.capability_policy_asgi import _observability_path_for

    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/%s" %d', ("127.0.0.1", "GET", target, "1.1", 403), None,
    )
    assert logging_utils.InvitationPathLogFilter().filter(record)
    for text in (record.getMessage(), log_buffer.sanitize_string(target),
                 _observability_path_for(None, target.split("example.test")[-1])):
        assert "raw-private-" not in text and "/operator/practice/quality" in text
    assert log_buffer.sanitize_string("/operator/practice/quality-control/public") == (
        "/operator/practice/quality-control/public"
    )
