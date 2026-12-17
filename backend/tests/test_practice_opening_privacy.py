"""Opening gates and purge failure observability, without a database or transport."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services import practice_report_service as service
from app.services import practice_report_purge_worker as worker


class NoDatabase:
    async def execute(self, *_args, **_kwargs):
        raise AssertionError("closed collection reached a database write")


def report_service():
    return service.PracticeReportService(
        NoDatabase(),
        signing_key="synthetic-opening-test-key-0000000000000000",
        frontend_url="https://example.test",
    )


@pytest.mark.anyio
@pytest.mark.parametrize("note", [None, "", "synthetic private note"])
async def test_note_write_is_closed_before_even_an_empty_revision(note):
    with pytest.raises(service.ReportError) as error:
        await report_service().note_write(str(uuid4()), uuid4(), note)
    assert error.value.code == "practice_text_collection_closed"
    assert error.value.status_code == 409


@pytest.mark.anyio
async def test_reflection_write_is_closed_even_for_empty_answers(monkeypatch):
    subject = report_service()
    subject.report_context = AsyncMock(return_value=(
        {"status": "accepted"}, {}, [], None, {}
    ))
    with pytest.raises(service.ReportError) as error:
        await subject.reflection_write(str(uuid4()), uuid4(), SimpleNamespace())
    assert error.value.code == "practice_text_collection_closed"


@pytest.mark.anyio
@pytest.mark.parametrize("note", ["", "synthetic private note"])
async def test_new_structured_response_cannot_smuggle_a_note(monkeypatch, note):
    subject = report_service()
    subject.actor_booking = AsyncMock(return_value={"id": uuid4()})
    monkeypatch.setattr(service.repo, "command", AsyncMock(return_value=None))
    data = {"command_id": str(uuid4()), "note": note}
    payload = SimpleNamespace(model_dump=lambda **_: data)
    with pytest.raises(service.ReportError) as error:
        await subject.response_write(str(uuid4()), uuid4(), payload)
    assert error.value.code == "practice_text_collection_closed"


@pytest.mark.anyio
async def test_note_only_correction_is_closed_even_with_null_body(monkeypatch):
    subject = report_service()
    booking_id = uuid4()
    subject.actor_booking = AsyncMock(return_value={"id": booking_id})
    monkeypatch.setattr(service.repo, "one", AsyncMock(return_value={"booking_id": booking_id}))
    monkeypatch.setattr(service.repo, "command", AsyncMock(return_value=None))
    data = {"command_id": str(uuid4()), "note": None, "kind": "note_revision"}
    payload = SimpleNamespace(model_dump=lambda **_: data, kind="note_revision")
    with pytest.raises(service.ReportError) as error:
        await subject.response_write(str(uuid4()), uuid4(), payload, correction=True)
    assert error.value.code == "practice_text_collection_closed"


@pytest.mark.anyio
async def test_closed_note_gate_does_not_replace_structured_response_authority(monkeypatch):
    subject = report_service()
    subject.actor_booking = AsyncMock(return_value={"id": uuid4()})
    subject.member = AsyncMock(side_effect=RuntimeError("structured_authority_reached"))
    monkeypatch.setattr(service.repo, "command", AsyncMock(return_value=None))
    monkeypatch.setattr(service.repo, "latest_response", AsyncMock(return_value=None))
    data = {
        "command_id": str(uuid4()), "note": None,
        "held_as_booked": True, "recommends_provider": True,
        "not_family_attestation": True,
    }
    payload = SimpleNamespace(model_dump=lambda **_: data)
    with pytest.raises(RuntimeError, match="structured_authority_reached"):
        await subject.response_write(str(uuid4()), uuid4(), payload)


class FakeConnection:
    @asynccontextmanager
    async def transaction(self):
        yield self


class FakePool:
    @asynccontextmanager
    async def connection(self):
        yield FakeConnection()


def worker_fixture(monkeypatch):
    target = uuid4()

    async def discover(_conn, *, after=None, **_):
        return [{"id": target}] if after is None else []

    monkeypatch.setattr(worker, "pool", FakePool())
    monkeypatch.setattr(worker.repo, "reports", discover)
    monkeypatch.setattr(worker.repo, "notes", AsyncMock(return_value=[]))
    monkeypatch.setattr(worker.repo, "close_terminal_cases", AsyncMock(return_value=0))
    monkeypatch.setattr(worker, "purge_report", AsyncMock(
        side_effect=RuntimeError("PRIVATE_EXCEPTION_CONTENT_MUST_NOT_BE_LOGGED")))
    monkeypatch.setattr(worker.repo, "overdue_bodies", AsyncMock(return_value={
        "overdue_open": 1, "overdue_reports": 1, "overdue_notes": 0,
        "oldest_overdue_seconds": 172800,
    }))


@pytest.mark.anyio
async def test_repeated_failed_purge_remains_in_overdue_count(monkeypatch, caplog):
    worker_fixture(monkeypatch)
    for _ in range(2):
        counts = await worker.run_once(batch_size=1)
        assert counts["retry_pending"] == 1
        assert counts["purge_overdue_open"] == 1
        assert counts["purge_overdue"] == 1
        assert counts.get("purge_overdue_completed", 0) == 0
        assert counts["purge_oldest_overdue_seconds"] == 172800
    assert "PRIVATE_EXCEPTION_CONTENT" not in caplog.text
    assert "purge_overdue_open count=1" in caplog.text


@pytest.mark.anyio
async def test_overdue_observation_runs_even_if_discovery_fails(monkeypatch, caplog):
    worker_fixture(monkeypatch)
    monkeypatch.setattr(worker.repo, "reports", AsyncMock(side_effect=RuntimeError("discovery_failed")))
    with pytest.raises(RuntimeError, match="discovery_failed"):
        await worker.run_once()
    worker.repo.overdue_bodies.assert_awaited_once()
    assert "purge_overdue_open count=1" in caplog.text


@pytest.mark.anyio
async def test_failed_overdue_observation_is_unknown_not_a_zero_pass(monkeypatch):
    worker_fixture(monkeypatch)
    monkeypatch.setattr(worker.repo, "overdue_bodies", AsyncMock(side_effect=RuntimeError("offline")))
    counts = await worker.run_once()
    assert counts["overdue_observation_failed"] == 1
    assert "purge_overdue_open" not in counts
