from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import pytest

from app.services import gathering_recording_service as service
from tests.test_canonical_recording_lifecycle_rp2i import (
    GATHERING_ID,
    TEACHER_ID,
    FakeRecordingRepository,
    accepted_availability,
)


pytestmark = pytest.mark.anyio("asyncio")


class ConcurrentRecordingRepository(FakeRecordingRepository):
    def __init__(self) -> None:
        super().__init__()
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            yield self


async def _start_and_activate(repo: ConcurrentRecordingRepository) -> None:
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-initial",
        availability=accepted_availability(),
        repository=repo,
    )
    repo.enqueue_evidence(evidence_id="active-initial", classification="active")
    await service.handle_normalized_provider_evidence(
        "active-initial", repository=repo
    )


async def test_concurrent_starts_converge_on_one_recording_attempt_and_command() -> None:
    repo = ConcurrentRecordingRepository()

    results = await asyncio.gather(
        *(
            service.request_start(
                gathering_id=GATHERING_ID,
                actor_subject_id=TEACHER_ID,
                request_id=f"start-{index}",
                availability=accepted_availability(),
                repository=repo,
            )
            for index in range(20)
        )
    )

    recording_ids = {
        result.recording.recording_id
        for result in results
        if result.recording is not None
    }
    attempt_ids = {
        result.recording.current_attempt_id
        for result in results
        if result.recording is not None
    }
    command_ids = {result.command_id for result in results}
    assert len(recording_ids) == 1
    assert len(attempt_ids) == 1
    assert len(command_ids) == 1
    assert repo.created_recording_count == 1
    assert repo.created_attempt_count == 1
    assert sum(result.idempotent for result in results) == 19


async def test_concurrent_stop_and_end_live_reuse_one_obligation_and_stop_command() -> None:
    repo = ConcurrentRecordingRepository()
    await _start_and_activate(repo)

    results = await asyncio.gather(
        service.request_stop(
            gathering_id=GATHERING_ID,
            actor_subject_id=TEACHER_ID,
            request_id="teacher-stop",
            repository=repo,
        ),
        service.ensure_end_live_obligation(
            gathering_id=GATHERING_ID,
            actor_subject_id=TEACHER_ID,
            request_id="end-live",
            repository=repo,
        ),
        service.request_stop(
            gathering_id=GATHERING_ID,
            actor_subject_id=TEACHER_ID,
            request_id="teacher-stop-redelivery",
            repository=repo,
        ),
    )

    assert {result.recording.state for result in results if result.recording} == {
        "stop_requested"
    }
    assert len({result.obligation_id for result in results}) == 1
    assert len({result.command_id for result in results}) == 1
    stop_commands = [
        command
        for command in repo.commands.values()
        if command["command_kind"] == "stop"
    ]
    assert len(stop_commands) == 1


async def test_stop_winning_before_active_evidence_preserves_stop_requested() -> None:
    repo = ConcurrentRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.command_id is not None
    await service.record_provider_command_result(
        command_id=started.command_id,
        result="acknowledged",
        provider_reference_id="protected-egress-reference",
        repository=repo,
    )
    stopped = await service.ensure_end_live_obligation(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="end-live-1",
        repository=repo,
    )
    assert stopped.recording is not None
    assert stopped.recording.state == "stop_requested"
    repo.enqueue_evidence(evidence_id="late-active", classification="active")

    accepted = await service.handle_normalized_provider_evidence(
        "late-active", repository=repo
    )

    assert accepted.recording is not None
    assert accepted.recording.state == "stop_requested"
    assert accepted.recording.accepted_segment_id is not None
    assert repo.created_segment_count == 1


async def test_end_live_cancellation_makes_unclaimed_start_dispatch_stale() -> None:
    repo = ConcurrentRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.command_id is not None
    await service.ensure_end_live_obligation(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="end-live-1",
        repository=repo,
    )

    with pytest.raises(
        service.GatheringRecordingConflictError,
        match="recording_start_dispatch_stale",
    ):
        await service.claim_provider_command_for_dispatch(
            command_id=started.command_id,
            expected_recording_version=1,
            live_running=False,
            repository=repo,
        )


async def test_duplicate_terminal_evidence_creates_one_completion_and_handoff() -> None:
    repo = ConcurrentRecordingRepository()
    await _start_and_activate(repo)
    repo.enqueue_evidence(
        evidence_id="terminal-shared",
        classification="terminal_success",
        descriptor_candidate={
            "provider": "livekit",
            "output_slot_id": "slot-1",
            "provider_object_reference": "protected-object-reference",
            "resolution_version": 1,
        },
    )

    results = await asyncio.gather(
        *(
            service.handle_normalized_provider_evidence(
                "terminal-shared", repository=repo
            )
            for _ in range(12)
        )
    )

    assert sum(result.disposition == "completed" for result in results) == 1
    assert sum(
        result.disposition == "evidence_already_processed" for result in results
    ) == 11
    assert repo.created_handoff_count == 1
    assert repo.recording is not None
    assert repo.recording["state"] == "completed"


async def test_stale_attempt_evidence_cannot_mutate_current_attempt() -> None:
    repo = ConcurrentRecordingRepository()
    started = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    assert started.recording is not None
    stale_attempt = started.recording.current_attempt_id
    assert stale_attempt is not None
    assert repo.recording is not None
    repo.recording["current_attempt_state"] = "closed_never_active"
    retried = await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="retry-1",
        retry=True,
        availability=accepted_availability(recording_absent=False),
        repository=repo,
    )
    assert retried.recording is not None
    current_attempt = retried.recording.current_attempt_id
    assert current_attempt != stale_attempt
    repo.enqueue_evidence(
        evidence_id="stale-active",
        classification="active",
        attempt_id=stale_attempt,
    )

    result = await service.handle_normalized_provider_evidence(
        "stale-active", repository=repo
    )

    assert result.disposition == "stale_evidence_rejected"
    assert result.recording is not None
    assert result.recording.current_attempt_id == current_attempt
    assert result.recording.state == "start_requested"
    assert repo.created_segment_count == 0


async def test_reconciliation_wrapper_uses_caller_transaction_without_commit() -> None:
    repo = ConcurrentRecordingRepository()
    await service.request_start(
        gathering_id=GATHERING_ID,
        actor_subject_id=TEACHER_ID,
        request_id="start-1",
        availability=accepted_availability(),
        repository=repo,
    )
    repo.enqueue_evidence(evidence_id="unknown-1", classification="indeterminate")

    result = await service.require_reconciliation_for_evidence(
        "unknown-1",
        "provider_worker_exhausted",
        repository=repo,
        conn=repo,
    )

    assert result.recording is not None
    assert result.recording.state == "reconciliation_required"
    assert repo.evidence_queue_state["unknown-1"] == "reconciliation_required"


async def test_repository_protocol_keeps_product_owners_outside_recording() -> None:
    method_names = {
        name
        for name, _member in inspect_members(service.GatheringRecordingRepository)
    }
    assert "complete_recording_with_handoff" in method_names
    assert not any("replay" in name or "media" in name for name in method_names)


def inspect_members(value: Any) -> list[tuple[str, Any]]:
    return [
        (name, getattr(value, name))
        for name in dir(value)
        if not name.startswith("_")
    ]
