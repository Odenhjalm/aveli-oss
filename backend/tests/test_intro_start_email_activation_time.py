from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services import intro_start_email_service as service
from app.services import intro_start_email_worker as worker

pytestmark = pytest.mark.anyio("asyncio")
ACTIVATION = datetime(2026, 9, 29, 6, tzinfo=timezone.utc)


class DatabaseReached(Exception):
    pass


class ObservedPool:
    def connection(self):
        raise DatabaseReached


async def test_start_worker_never_reads_or_queues_before_activation(monkeypatch):
    monkeypatch.setattr(worker.settings, "intro_start_email_not_before", ACTIVATION)
    monkeypatch.setattr(worker, "within_send_window", lambda now: True)
    monkeypatch.setattr(worker, "pool", ObservedPool())
    assert await worker.run_once(now=ACTIVATION - timedelta(microseconds=1)) == 0
    with pytest.raises(DatabaseReached):
        await worker.run_once(now=ACTIVATION)


async def test_sender_refuses_early_queued_letter_before_any_lookup(monkeypatch):
    monkeypatch.setattr(service.settings, "intro_start_email_worker_enabled", True)
    monkeypatch.setattr(service.settings, "intro_start_email_not_before", ACTIVATION)
    delivery = {
        "notification_type": "intro_start_email",
        "notification_id": str(uuid4()),
        "delivery_id": str(uuid4()),
        "user_id": str(uuid4()),
        "payload_json": {"occasion": "day_1", "variant": "nyfiken", "arm": "send"},
    }
    result = await service.deliver_email_for_notification(
        object(), delivery, now=ACTIVATION - timedelta(seconds=1)
    )
    assert result == ("suppressed", "intro start email activation is scheduled")


def test_activation_time_requires_explicit_timezone():
    with pytest.raises(ValidationError, match="timezone"):
        Settings(INTRO_START_EMAIL_NOT_BEFORE="2026-09-29T08:00:00")
    settings = Settings(INTRO_START_EMAIL_NOT_BEFORE="2026-09-29T08:00:00+02:00")
    assert settings.intro_start_email_not_before == ACTIVATION


def test_no_activation_time_preserves_existing_immediate_schedule():
    assert Settings().intro_start_email_not_before is None
