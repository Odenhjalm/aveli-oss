
from uuid import uuid4

import pytest

from app.services import notification_contracts as contracts
from app.services import notification_service, pro_text_catalog
from app.services.notification_contracts import validate_notification_payload


def test_the_pro_decision_is_in_app_only_and_off_the_preference_surface():
    assert "pro_decision" in contracts.SUPPORTED_NOTIFICATION_TYPES
    assert contracts.default_notification_channels("pro_decision") == ("in_app",)
    assert all("pro_decision" not in members for _, members in contracts.PREFERENCE_SURFACE_ROWS)


def test_the_payload_names_a_decision_and_a_closed_outcome():
    decision = str(uuid4())
    out = validate_notification_payload("pro_decision", {"decision_id": decision, "outcome": "suspended",
                                                         "reason_code": "conduct_health_care", "extra": "x"})
    assert out.payload == {"decision_id": decision, "outcome": "suspended", "reason_code": "conduct_health_care"}
    assert validate_notification_payload("pro_decision", {"decision_id": decision, "outcome": "restored"}).payload == {
        "decision_id": decision, "outcome": "restored"}
    with pytest.raises(ValueError):
        validate_notification_payload("pro_decision", {"decision_id": decision, "outcome": "approved"})
    with pytest.raises(ValueError):
        validate_notification_payload("pro_decision", {"decision_id": decision, "outcome": "rejected"})
    with pytest.raises(ValueError):
        validate_notification_payload("pro_decision", {"decision_id": "nope", "outcome": "restored"})


@pytest.mark.parametrize(("payload", "title", "body"), [
    ({"outcome": "rejected", "reason_code": "conduct_promises_results"},
     "Din ansökan till Aveli Pro godkändes inte",
     "Avslag på grund av en resultatgaranti."),
    ({"outcome": "suspended", "reason_code": "conduct_health_care"},
     "Aveli Pro är stoppat för ditt konto",
     "Påståenden om vård har lett till pausad åtkomst. "
     "Kontakta demoansvarig vid frågor om pausen."),
    ({"outcome": "restored"},
     "Stoppet för Aveli Pro är hävt",
     "Pro-kontot är åter tillgängligt."),
])
def test_the_notice_reads_the_pro_catalog(payload, title, body):
    notice = notification_service.pro_decision_notice({"id": "n1", "payload": payload})
    assert notice == {"id": "n1", "title": title, "body": body, "read_label": "Jag har läst beslutet"}


def test_the_new_rows_wait_for_c4_v9_with_the_rows_they_carry():
    ids = {k for k in pro_text_catalog.MEMBER_TEXTS if k.startswith("pro.decision_notice.")}
    assert len(ids) == 5 and ids <= pro_text_catalog.P10A_PENDING
