from html.parser import HTMLParser
import logging
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import email_opt_out, email_service, email_verification
from app.services.email_footer import BUTTON_LABEL, with_unsubscribe_footer


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs)["href"])


@pytest.mark.anyio
async def test_guest_unsubscribes_from_the_delivered_invitation(monkeypatch):
    messages = []

    def capture(payload, _key):
        messages.append(payload)
        return {"id": "test-message-id"}

    monkeypatch.setattr(email_service, "_send_resend_message", capture)
    monkeypatch.setattr(email_service.settings, "resend_api_key", "test")
    monkeypatch.setattr(email_service.settings, "email_from", "aveli@example.test")
    monkeypatch.setattr(email_service.settings, "frontend_base_url", "https://app.example.test")

    guest = f"guest-{uuid4().hex}@example.test"
    await email_service.send_invitation_email(to_email=guest, token="invite-test", required=True)
    message = messages[0]
    url = Links(message["html"]).links[-1]
    assert BUTTON_LABEL in message["html"]
    assert message["text"].endswith(url)
    assert message["headers"]["List-Unsubscribe"] == f"<{url}>"
    assert message["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

    async with AsyncClient(transport=ASGITransport(app=app)) as client:
        assert (await client.get(url)).status_code == 200
        assert not await email_opt_out.is_suppressed(guest)
        assert (await client.post(url, data={"List-Unsubscribe": "One-Click"})).status_code == 200

    with pytest.raises(email_service.EmailRecipientOptedOut):
        await email_service.send_email(guest.upper(), "Nästa utskick", text_body="Text")
    assert len(messages) == 1
    await email_service.send_email("other@example.test", "Nästa utskick", text_body="Text")
    assert len(messages) == 2

    # Both account-security entry points retain the existing delivery policy
    # and still carry the guest's usable unsubscribe button.
    await email_verification.send_verification_email(guest)
    await email_verification.send_password_reset_email(guest)
    assert len(messages) == 4
    for message in messages[-2:]:
        assert Links(message["html"]).links[-1] == url
        assert message["text"].endswith(url)


def test_footer_keeps_plain_text_content_and_links_clickable():
    text = "Din inbjudan <test>\nhttps://example.test/join?a=1&b=2"
    url = "https://example.test/unsubscribe?t=test"
    plain, html = with_unsubscribe_footer(text, None, url)
    assert plain.startswith(text) and plain.endswith(url)
    assert "&lt;test&gt;" in html
    assert Links(html).links == ["https://example.test/join?a=1&b=2", url]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case,expected,calls",
    [
        ("sent", "sent", 1),
        ("optional", "log_only", 0),
        ("required", email_service.EMAIL_TRANSPORT_UNAVAILABLE, 0),
        ("missing_body", email_service.EMAIL_DELIVERY_FAILED, 0),
        ("suppression_failure", email_service.EMAIL_TRANSPORT_UNAVAILABLE, 0),
        ("sdk_failure", email_service.EMAIL_DELIVERY_FAILED, 1),
    ],
)
async def test_delivery_diagnostics_keep_message_and_provider_details_private(
    case, expected, calls, monkeypatch, caplog,
):
    marker = uuid4().hex
    address = f"{marker}@example.test"
    accepted_calls = 0

    def transport(payload, key):
        nonlocal accepted_calls
        accepted_calls += 1
        if case == "sdk_failure":
            raise RuntimeError(marker)
        return {"id": "synthetic-acceptance"}

    async def suppression(recipient, *, conn):
        if case == "suppression_failure":
            raise RuntimeError(marker)
        return False

    monkeypatch.setattr(email_service, "_send_resend_message", transport)
    monkeypatch.setattr(email_opt_out, "is_suppressed", suppression)
    monkeypatch.setattr(email_service.settings, "email_from", "system@example.test")
    monkeypatch.setattr(email_service.settings, "resend_api_key", None if case in {"required", "optional"} else "test")
    caplog.set_level(logging.DEBUG, logger=email_service.__name__)
    try:
        result = await email_service.send_email(
            address, marker, None if case == "missing_body" else marker, required=case != "optional",
        )
    except email_service.EmailServiceError as exc:
        outcome = exc.code
        assert exc.__cause__ is None and exc.__context__ is None
    else:
        outcome = result.mode
    assert outcome == expected
    assert accepted_calls == calls
    assert all(marker not in record.getMessage() and record.exc_info is None
               for record in caplog.records if record.name == email_service.__name__)
