"""Isolated message construction and cancellation at the teacher SDK boundary."""

import asyncio
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import email_service
from app.services.teacher_sender_catalog import TeacherSenderBlocked
from app.services.teacher_sender_identity import TeacherMailSource


SOURCE = TeacherMailSource("gathering", UUID(int=1), UUID(int=2))
TO = "receiver@example.test"
FROM = "Fröjd på Aveli <frojd@example.invalid>"
REPLY = "support@example.invalid"
URL = "https://example.test/unsubscribe"
PRIVATE = "private-fixture-marker"


class TransportFence:
    def __init__(self):
        self.open = False
        self.entries = 0
        self.support_current = True
        self.fail_release = False

    def ensure_current(self):
        if not self.support_current:
            raise TeacherSenderBlocked("teacher_support_unverified")

    @asynccontextmanager
    async def handoff(self, source, *, recipient):
        assert source is SOURCE
        assert recipient == TO
        self.open = True
        self.entries += 1
        try:
            yield SimpleNamespace(from_header=FROM, reply_to=REPLY, ensure_current=self.ensure_current)
        finally:
            self.open = False
            if self.fail_release:
                raise TeacherSenderBlocked("teacher_handoff_uncertain")


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture
def fence(monkeypatch):
    # Exercise just the transport. Acceptance tests use the real two-authority resolver.
    monkeypatch.setattr(email_service, "TeacherSenderResolver", TransportFence)
    monkeypatch.setattr(email_service.settings, "resend_api_key", "test")
    monkeypatch.setattr(email_service.settings, "email_from", None)
    monkeypatch.setattr(email_service.resend, "api_key", None)
    monkeypatch.setattr(email_service.email_opt_out, "unsubscribe_url", lambda recipient: URL)

    async def allowed(recipient, *, conn):
        assert recipient == TO
        return False

    def unexpected_call(*args, **kwargs):
        pytest.fail("unexpected provider call")

    monkeypatch.setattr(email_service.email_opt_out, "is_suppressed", allowed)
    monkeypatch.setattr(email_service.resend.Emails, "send", unexpected_call)
    return TransportFence()


async def send(fence, **overrides):
    args = dict(source=SOURCE, resolver=fence, to_email=TO, subject="Hälsning", text_body="Hej")
    args.update(overrides)
    return await email_service.send_teacher_email(**args)


@pytest.mark.anyio
async def test_sdk_fields_and_ordinary_mail_regression(monkeypatch, fence):
    checked = []
    mismatches = []

    def capture(payload, *, options):
        expected_fields = {"to", "from", "subject", "html", "text", "headers"}
        checks = {
            "recipient": payload["to"] == [TO],
            "subject": payload["subject"] == "Hälsning",
            "text_footer": payload["text"].endswith(URL),
            "html_footer": URL in payload["html"],
            "unsubscribe": payload["headers"]["List-Unsubscribe"] == f"<{URL}>",
            "one_click": payload["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click",
        }
        if fence.open:
            expected_fields.add("reply_to")
            checks["teacher_from"] = payload["from"] == FROM
            checks["teacher_reply_to"] = payload["reply_to"] == REPLY
            checks["idempotency"] = options == {"idempotency_key": "fixture-delivery"}
        else:
            checks["system_from"] = payload["from"] == "Aveli <service@example.test>"
            checks["ordinary_headers"] = payload["headers"].get("X-Ordinary-Extension") == "keep"
            checks["ordinary_options"] = options is None
        checks["fields"] = set(payload) == expected_fields
        # Only field names and call types enter assertion output.
        mismatches.extend(label for label, valid in checks.items() if not valid)
        checked.append("teacher" if fence.open else "ordinary")
        return {"id": "test-provider-receipt"}

    monkeypatch.setattr(email_service.resend.Emails, "send", capture)
    result = await send(fence, headers={"LIST-UNSUBSCRIBE": "<https://other.example.test>"},
                        idempotency_key="fixture-delivery")
    assert result.mode == "sent"
    assert result.provider_message_id == "test-provider-receipt"
    monkeypatch.setattr(email_service.settings, "email_from", "Aveli <service@example.test>")
    await email_service.send_email(TO, "Hälsning", "Hej", headers={"X-Ordinary-Extension": "keep"})
    assert checked == ["teacher", "ordinary"]
    assert mismatches == []


@pytest.mark.anyio
@pytest.mark.parametrize("name", [
    "fRoM", "sEnDeR", "rEPly-To", "To", "Cc", "Bcc", "Envelope-To", "Return-Path",
    "Resent-From", "Resent-Bcc", "X-Anything", "List-Unsubscribe\n",
])
async def test_unowned_headers_fail_before_handoff(name, fence):
    with pytest.raises(TeacherSenderBlocked) as caught:
        await send(fence, headers={name: PRIVATE})
    assert caught.value.reason == "teacher_email_headers_invalid"
    assert fence.entries == 0


@pytest.mark.anyio
@pytest.mark.parametrize("overrides", [
    {"headers": {"List-Unsubscribe-Post": "x\r\ny"}},
    {"headers": "not-a-mapping"},
    {"to_email": "a@example.test,b@example.test"},
    {"to_email": "<a@example.test>"},
    {"to_email": "a@example.test\n"},
    {"subject": "x\ny"},
    {"idempotency_key": "id\r\n"},
    {"resolver": SimpleNamespace()},
    {"source": SimpleNamespace()},
])
async def test_invalid_fields_and_duck_typed_authorities_block(fence, overrides):
    with pytest.raises(TeacherSenderBlocked):
        await send(fence, **overrides)
    assert fence.entries == 0


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["missing_key", "opted_out", "suppression_error"])
async def test_ordinary_suppression_and_transport_checks_are_mandatory(monkeypatch, fence, failure):
    async def suppression(recipient, *, conn):
        if failure == "suppression_error":
            raise ValueError(PRIVATE)
        return True

    if failure == "missing_key":
        monkeypatch.setattr(email_service.settings, "resend_api_key", None)
    monkeypatch.setattr(email_service.email_opt_out, "is_suppressed", suppression)
    expected = (email_service.EmailRecipientOptedOut if failure == "opted_out"
                else email_service.EmailTransportUnavailableError)
    with pytest.raises(expected) as caught:
        await send(fence)
    assert PRIVATE not in str(caught.value)
    assert caught.value.__context__ is None
    assert fence.entries == 0


@pytest.mark.anyio
@pytest.mark.parametrize("outcome", [
    "sensitive_exception", "lookalike_rejection", "missing_id", "invalid_id", "address_id", "url_id",
])
async def test_uncertain_handoff_does_not_log_private_data_or_claim_acceptance(monkeypatch, caplog, fence, outcome):
    calls = 0

    def sdk_send(_payload, *, options):
        nonlocal calls
        calls += 1
        if outcome == "sensitive_exception":
            raise RuntimeError(PRIVATE)
        if outcome == "lookalike_rejection":
            raise TeacherSenderBlocked("teacher_support_unverified")
        if outcome == "missing_id":
            return {}
        return {"id": {"address_id": TO, "url_id": URL, "invalid_id": "x\r\ny"}[outcome]}

    monkeypatch.setattr(email_service.resend.Emails, "send", sdk_send)
    with pytest.raises(TeacherSenderBlocked) as caught:
        await send(fence, subject=PRIVATE, text_body=PRIVATE)
    assert caught.value.reason == "teacher_handoff_uncertain"
    assert caught.value.__context__ is None
    assert PRIVATE not in caplog.text
    assert not fence.open
    assert calls == 1


@pytest.mark.anyio
@pytest.mark.parametrize("accepted,fail_release", [(True, False), (False, False), (True, True)])
async def test_cancellation_keeps_fence_until_inflight_sdk_returns(monkeypatch, fence, accepted, fail_release):
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    held = []
    fence.fail_release = fail_release

    def sdk_send(_payload, *, options):
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(5):
            raise TimeoutError("fixture deadline")
        held.append(fence.open)
        if not accepted:
            raise RuntimeError(PRIVATE)
        return {"id": "test-receipt"}

    monkeypatch.setattr(email_service.resend.Emails, "send", sdk_send)
    handoff = asyncio.create_task(send(fence))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        for _ in range(2):
            handoff.cancel()
            await asyncio.sleep(0)
            assert fence.open
        release.set()
        with pytest.raises(email_service.TeacherEmailHandoffCancelled) as caught:
            await asyncio.wait_for(handoff, 2)
    finally:
        release.set()
    assert held == [True]
    assert not fence.open
    assert caught.value.outcome == ("accepted" if accepted else "uncertain")
    assert caught.value.provider_message_id == ("test-receipt" if accepted else None)
    assert PRIVATE not in repr(caught.value)
    assert caught.value.__context__ is None


@pytest.mark.anyio
async def test_cancelled_queued_worker_does_not_enter_sdk(monkeypatch, fence):
    loop = asyncio.get_running_loop()
    queued = asyncio.Event()
    waiting = loop.create_future()
    entry = []

    def delay(_executor, func, *args):
        entry.append(lambda: func(*args))
        queued.set()
        return waiting

    monkeypatch.setattr(loop, "run_in_executor", delay)
    handoff = asyncio.create_task(send(fence))
    await asyncio.wait_for(queued.wait(), 2)
    handoff.cancel()
    await asyncio.sleep(0)
    assert fence.open
    waiting.set_result(entry[0]())
    with pytest.raises(email_service.TeacherEmailHandoffCancelled) as caught:
        await asyncio.wait_for(handoff, 2)
    assert not fence.open
    assert caught.value.outcome == "not_submitted"
    assert caught.value.provider_message_id is None


@pytest.mark.anyio
async def test_worker_rechecks_support_at_sdk_entry(monkeypatch, fence):
    loop = asyncio.get_running_loop()
    executor = loop.run_in_executor

    def expire_while_queued(pool, callback, *args):
        fence.support_current = False
        return executor(pool, callback, *args)

    monkeypatch.setattr(loop, "run_in_executor", expire_while_queued)
    with pytest.raises(TeacherSenderBlocked) as caught:
        await send(fence)
    assert caught.value.reason == "teacher_support_unverified"
    assert fence.entries == 1
    assert not fence.open


@pytest.mark.anyio
async def test_confirmed_sdk_receipt_survives_fence_release_failure(monkeypatch, fence):
    monkeypatch.setattr(email_service.resend.Emails, "send", lambda *args, **kwargs: {"id": "test-receipt"})
    fence.fail_release = True
    result = await send(fence)
    assert result.mode == "sent"
    assert result.provider_message_id == "test-receipt"


@pytest.mark.anyio
async def test_release_failure_does_not_make_known_non_submission_uncertain(fence):
    fence.support_current = False
    fence.fail_release = True
    with pytest.raises(email_service.EmailTransportUnavailableError) as caught:
        await send(fence)
    assert caught.value.__context__ is None
    assert not fence.open
