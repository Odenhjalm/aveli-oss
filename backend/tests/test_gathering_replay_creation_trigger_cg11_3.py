
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.services import gathering_replay_creation_trigger_worker as worker
from app.services import gathering_replay_service as creation_service


pytestmark = pytest.mark.anyio("asyncio")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKER_PATH = BACKEND_ROOT / "app/services/gathering_replay_creation_trigger_worker.py"


@pytest.fixture(autouse=True)
async def _no_leaked_task():
    yield
    await worker.stop_worker()


async def test_the_trigger_does_not_start_while_its_flag_is_false(caplog) -> None:
    with caplog.at_level("INFO"):
        await worker.start_worker(enabled=False)
    assert worker._worker_task is None
    assert "gathering_replay_creation_trigger_disabled" in caplog.text


async def test_the_trigger_ships_disabled_by_default() -> None:
    from app.config import settings

    # §4.12: built, deployed and certifiable with the trigger inert. Enabling
    # it is a separate operational act.
    assert settings.gathering_replay_creation_trigger_enabled is False
    assert settings.gathering_replay_creation_trigger_interval_seconds == 60
    assert settings.gathering_replay_creation_trigger_batch_size == 25


async def test_the_trigger_starts_and_stops_when_enabled(monkeypatch) -> None:
    async def _no_candidates(*, limit: int, conn: Any = None):  # noqa: ARG001
        return []

    monkeypatch.setattr(
        worker.candidates_repo, "list_creation_candidates", _no_candidates
    )
    await worker.start_worker(
        enabled=True, poll_interval_seconds=3600, batch_size=5
    )
    assert worker._worker_task is not None
    assert not worker._worker_task.done()
    await worker.stop_worker()
    assert worker._worker_task is None


async def test_run_once_asks_for_creation_per_candidate(monkeypatch) -> None:
    asked: list[tuple[str, str]] = []

    async def _candidates(*, limit: int, conn: Any = None):  # noqa: ARG001
        return [
            {"gathering_id": "g-1", "media_id": "m-1", "media_state": "ready"},
            {"gathering_id": "g-2", "media_id": "m-2", "media_state": "ready"},
        ]

    class _Result:
        disposition = "replay_created"
        entity_state = "hidden"
        authority_version = 1

    async def _request(*, gathering_id: str, request_id: str, **_: Any):
        asked.append((gathering_id, request_id))
        return _Result()

    monkeypatch.setattr(
        worker.candidates_repo, "list_creation_candidates", _candidates
    )
    monkeypatch.setattr(creation_service, "request_replay_creation", _request)

    created = await worker.run_once(batch_size=10)
    assert created == 2
    assert [g for g, _ in asked] == ["g-1", "g-2"]
    # Deterministic per (Gathering, Media): exact redelivery converges on one
    # evaluation envelope rather than opening a new one every cycle.
    assert asked[0][1] == "cg11-3-trigger:g-1:m-1"
    assert asked[1][1] == "cg11-3-trigger:g-2:m-2"
    assert asked[0][1] == worker._request_id(gathering_id="g-1", media_id="m-1")


async def test_a_refused_creation_is_a_normal_outcome_and_does_not_stop_the_batch(
    monkeypatch, caplog
) -> None:
    async def _candidates(*, limit: int, conn: Any = None):  # noqa: ARG001
        return [
            {"gathering_id": "g-bad", "media_id": "m-1", "media_state": "ready"},
            {"gathering_id": "g-good", "media_id": "m-2", "media_state": "ready"},
        ]

    class _Result:
        disposition = "replay_created"
        entity_state = "hidden"
        authority_version = 1

    async def _request(*, gathering_id: str, request_id: str, **_: Any):  # noqa: ARG001
        if gathering_id == "g-bad":
            raise creation_service.ReplayCreationRejectedError(
                "replay_creation_media_not_ready"
            )
        return _Result()

    monkeypatch.setattr(
        worker.candidates_repo, "list_creation_candidates", _candidates
    )
    monkeypatch.setattr(creation_service, "request_replay_creation", _request)

    with caplog.at_level("INFO"):
        created = await worker.run_once(batch_size=10)

    # The refusal did not stop the batch, and it did not count as a creation.
    assert created == 1
    assert "gathering_replay_creation_trigger_refused" in caplog.text


async def test_an_unexpected_failure_skips_one_candidate_not_the_cycle(
    monkeypatch, caplog
) -> None:
    async def _candidates(*, limit: int, conn: Any = None):  # noqa: ARG001
        return [
            {"gathering_id": "g-boom", "media_id": "m-1", "media_state": "ready"},
            {"gathering_id": "g-ok", "media_id": "m-2", "media_state": "ready"},
        ]

    class _Result:
        disposition = "replay_created"
        entity_state = "hidden"
        authority_version = 1

    async def _request(*, gathering_id: str, request_id: str, **_: Any):  # noqa: ARG001
        if gathering_id == "g-boom":
            raise RuntimeError("connection reset")
        return _Result()

    monkeypatch.setattr(
        worker.candidates_repo, "list_creation_candidates", _candidates
    )
    monkeypatch.setattr(creation_service, "request_replay_creation", _request)

    with caplog.at_level("ERROR"):
        created = await worker.run_once(batch_size=10)
    assert created == 1
    assert "gathering_replay_creation_trigger_failed" in caplog.text


async def test_a_cancelled_creation_propagates_rather_than_being_swallowed(
    monkeypatch,
) -> None:
    async def _candidates(*, limit: int, conn: Any = None):  # noqa: ARG001
        return [{"gathering_id": "g-1", "media_id": "m-1", "media_state": "ready"}]

    async def _request(**_: Any):
        raise asyncio.CancelledError

    monkeypatch.setattr(
        worker.candidates_repo, "list_creation_candidates", _candidates
    )
    monkeypatch.setattr(creation_service, "request_replay_creation", _request)

    with pytest.raises(asyncio.CancelledError):
        await worker.run_once(batch_size=10)


async def test_no_candidates_is_a_no_op(monkeypatch) -> None:
    async def _candidates(*, limit: int, conn: Any = None):  # noqa: ARG001
        return []

    monkeypatch.setattr(
        worker.candidates_repo, "list_creation_candidates", _candidates
    )
    assert await worker.run_once(batch_size=10) == 0


def test_the_trigger_never_publishes() -> None:
    """§4.2: publication is never a continuation of creation."""

    source = WORKER_PATH.read_text(encoding="utf-8")
    for forbidden in (
        "publication_service",
        "publish_replay",
        "apirouter",
        "add_route",
        "insert into",
        "update app.",
        "delete from",
    ):
        assert forbidden not in source.lower(), forbidden


def test_the_worker_is_registered_in_the_mvp_worker_runtime() -> None:
    source = (BACKEND_ROOT / "app/services/mvp_worker.py").read_text(encoding="utf-8")
    assert "gathering_replay_creation_trigger_worker.start_worker" in source
    assert "gathering_replay_creation_trigger_worker.stop_worker" in source
    # Teardown is the reverse of startup: this worker starts last and stops
    # first, so its stop precedes the one it was started after.
    assert source.index(
        "gathering_replay_creation_trigger_worker.stop_worker"
    ) < source.index("live_lesson_email_worker.stop_worker")
