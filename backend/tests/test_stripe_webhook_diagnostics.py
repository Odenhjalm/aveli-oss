import json

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from app.main import protect_booking_diagnostics


@pytest.mark.parametrize(
    "source",
    [
        {"request": {"url": "https://aveli.example/api/stripe/webhook/?test=1"}},
        {"transaction": "POST /api/stripe/webhook"},
        {"tags": {"webhook.provider": "stripe"}},
    ],
)
def test_stripe_webhook_alarm_contains_only_operational_fields(source):
    class Capture(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    envelopes = []
    client = sentry_sdk.Client(
        dsn="https://synthetic@example.invalid/1",
        default_integrations=False,
        environment="production",
        enable_tracing=True,
        transport=Capture,
        before_send=protect_booking_diagnostics,
        before_send_transaction=protect_booking_diagnostics,
    )
    event = {
        "message": "synthetic-private-exception",
        "user": {"id": "synthetic-private-customer"},
        "breadcrumbs": {"values": [{"message": "synthetic-private-breadcrumb"}]},
        **source,
    }
    event.setdefault("request", {})["data"] = {"order_id": "synthetic-private-order"}
    event.setdefault("tags", {})["webhook.event_id"] = "synthetic-private-event"
    with sentry_sdk.Hub(client) as hub:
        hub.scope.add_attachment(bytes=b"synthetic-private-body", filename="receipt")
        alarm_id = hub.capture_event(event)
    client.close()

    (envelope,) = envelopes
    (item,) = envelope.items
    alarm = item.get_event()
    assert alarm["event_id"] == envelope.headers["event_id"] == alarm_id
    assert alarm["tags"] == {
        "webhook.provider": "stripe",
        "webhook.status": "failed",
        "alert_kind": "webhook_failure",
    }
    assert alarm["environment"] == "production"
    assert "synthetic-private" not in json.dumps([alarm, envelope.headers])


@pytest.mark.parametrize("status,level", [("success", "info"), ("rejected", "warning")])
def test_webhook_status_survives_without_customer_details(status, level):
    event = {
        "event_id": "1234567890abcdef" * 2,
        "transaction": "/api/stripe/webhook",
        "level": level,
        "tags": {"webhook.status": status},
    }
    report = protect_booking_diagnostics(event, {})
    assert report["tags"] == {"webhook.provider": "stripe", "webhook.status": status}
    assert report["level"] == level
    assert protect_booking_diagnostics(dict(event, type="transaction"), {}) is None


def test_unrelated_route_retains_its_diagnostics():
    event = {"transaction": "/api/stripe/webhook-settings", "message": "other route"}
    assert protect_booking_diagnostics(event, {}) is event
