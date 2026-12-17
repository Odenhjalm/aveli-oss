from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import gathering_recording_media_service as authority_service
from app.services import gathering_recording_media_worker as worker
from app.services import recording_media_tool_runner as media_tools
from app.services.gathering_recording_media_storage import (
    RecordingMediaStorageFailure,
    StoredRecordingMediaObject,
)
from app.services.recording_media_hls import (
    HlsAttemptFamily,
    HlsFamilyInspection,
    HlsMemberIntegrity,
    MediaProbe,
    MediaTimestampEvidence,
    ParsedHlsPlaylist,
    RecordingMediaHlsAttemptResult,
    ValidatedHlsFamily,
    VideoStreamProbe,
)
from app.services.recording_media_tool_runner import VerifiedMediaToolchain


pytestmark = pytest.mark.anyio("asyncio")


class FakeConnection:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakePool:
    def __init__(self) -> None:
        self.connections: list[FakeConnection] = []

    @asynccontextmanager
    async def connection(self):
        connection = FakeConnection()
        self.connections.append(connection)
        yield connection


def _ids() -> dict[str, str]:
    return {
        key: str(uuid4())
        for key in (
            "intake",
            "promotion",
            "artifact",
            "gathering",
            "recording",
            "media",
            "attempt",
            "registration",
            "descriptor",
            "artifact_attempt",
            "segment",
            "start",
            "terminal",
            "output_family",
            "validation",
        )
    }


def _claimed_media(ids: dict[str, str]) -> dict[str, object]:
    return {
        "media_id": ids["media"],
        "media_asset_id": ids["media"],
        "processing_attempt_id": ids["attempt"],
        "claim_token": str(uuid4()),
        "attempt_number": 1,
    }


def _claimed_postprocessing(ids: dict[str, str], *, stage: str) -> dict[str, object]:
    return {
        "postprocessing_obligation_id": str(uuid4()),
        "media_asset_id": ids["media"],
        "processing_attempt_id": ids["attempt"],
        "output_family_id": ids["output_family"],
        "validation_claim_token": str(uuid4()),
        "validation_evidence_id": (ids["validation"] if stage == "delivery" else None),
        "work_stage": stage,
        "execution_kind": "copy_remux",
        "accepted_source_sha256_digest": "e" * 64,
        "accepted_source_byte_count": 188,
        "accepted_source_duration_ms": 6000,
        "accepted_ingest_evidence_id": str(uuid4()),
        "accepted_ingest_storage_locator": "private/media/source",
        "accepted_ingest_storage_version": "v1",
        "accepted_ingest_sha256_digest": "e" * 64,
        "accepted_ingest_byte_count": 188,
        "accepted_ingest_evidence_fingerprint": "f" * 64,
    }


def _source_registration(ids: dict[str, str]) -> dict[str, object]:
    return {
        "media_id": ids["media"],
        "artifact_id": ids["artifact"],
        "gathering_id": ids["gathering"],
        "recording_id": ids["recording"],
        "completed_recording_version": 2,
        "artifact_attempt_id": ids["artifact_attempt"],
        "segment_id": ids["segment"],
        "start_evidence_decision_id": ids["start"],
        "terminal_evidence_decision_id": ids["terminal"],
        "descriptor_id": ids["descriptor"],
        "resolution_version": 1,
        "resolution_policy_version": "recording_output_descriptor_resolution_v1",
        "source_evidence_status": "complete",
        "accepted_source_identity_fingerprint": "a" * 64,
        "accepted_source_version_fingerprint": "b" * 64,
        "accepted_source_sha256_digest": "e" * 64,
        "accepted_source_byte_count": 188,
        "accepted_source_duration_ms": 6000,
        "provider_name": "local_test_provider",
        "provider_object_identity": "opaque-object",
        "storage_namespace": "recordings",
        "storage_object_key": "opaque-source",
        "storage_object_version": "version-1",
        "size_hint_bytes": 188,
    }


def _hls_result(tmp_path: Path) -> RecordingMediaHlsAttemptResult:
    family = HlsAttemptFamily(
        root=tmp_path,
        entry_playlist=tmp_path / "index.m3u8",
        segment_pattern=tmp_path / "segment_%05d.ts",
    )
    playlist = ParsedHlsPlaylist(
        PurePosixPath("index.m3u8"),
        "media",
        (),
        (PurePosixPath("segment_00000.ts"),),
        6.0,
    )
    inspection = HlsFamilyInspection(
        PurePosixPath("index.m3u8"),
        (playlist,),
        (PurePosixPath("segment_00000.ts"),),
        (6.0,),
    )
    members = (
        HlsMemberIntegrity(PurePosixPath("index.m3u8"), "playlist", "c" * 64, 64),
        HlsMemberIntegrity(PurePosixPath("segment_00000.ts"), "segment", "d" * 64, 188),
    )
    output_probe = MediaProbe(
        duration_seconds=6.0,
        video_streams=(VideoStreamProbe("h264", "yuv420p", 0.0),),
        container_names=("hls",),
    )
    return RecordingMediaHlsAttemptResult(
        "copy_remux",
        ValidatedHlsFamily(
            family,
            inspection,
            6.0,
            6.0,
            members,
            output_probe,
            6.0,
            True,
            True,
        ),
    )


async def test_run_once_verification_mode_has_zero_external_side_effects() -> None:
    class ExplodingPool:
        def connection(self):
            raise AssertionError("verification touched the database")

    result = await worker.run_once(
        verification_mode=True,
        repository=object(),
        connection_pool=ExplodingPool(),
        runtime=object(),  # type: ignore[arg-type]
    )

    assert result == worker.RecordingMediaWorkerRun()


async def test_start_worker_is_default_off_and_verification_is_idle() -> None:
    await worker.stop_worker()
    await worker.start_worker()
    assert worker.get_metrics()["worker_running"] is False

    await worker.start_worker(enabled=True, verification_mode=True)
    assert worker.get_metrics()["worker_running"] is True
    assert worker.get_metrics()["verification_mode"] is True
    await worker.stop_worker()
    assert worker.get_metrics()["worker_running"] is False


async def test_intake_acceptance_is_delegated_to_media_authority() -> None:
    ids = _ids()
    claim = {
        "intake_id": ids["intake"],
        "promotion_request_id": ids["promotion"],
        "claim_token": str(uuid4()),
        "intake_result": "pending",
    }

    class Repository:
        async def claim_next_promotion_intake(self, *, conn):
            del conn
            return claim

    calls: list[dict[str, object]] = []

    class Authority:
        async def accept_claimed_intake(self, **kwargs):
            calls.append(kwargs)
            return authority_service.RecordingMediaOperationResult(
                disposition="accepted",
                media=None,
                intake_id=ids["intake"],
                media_id=ids["media"],
            )

    decision = await worker.process_next_intake(
        repository=Repository(),
        authority=Authority(),
        connection_pool=FakePool(),
    )

    assert decision.status == "accepted"
    assert decision.media_id == ids["media"]
    assert calls[0]["promotion_request_id"] == ids["promotion"]
    assert calls[0]["claim_token"] == claim["claim_token"]
    assert calls[0]["max_attempts"] == worker.settings.recording_media_max_attempts


async def test_intake_unknown_result_enters_authority_reconciliation() -> None:
    ids = _ids()
    claim_token = str(uuid4())

    class Repository:
        async def claim_next_promotion_intake(self, *, conn):
            del conn
            return {
                "intake_id": ids["intake"],
                "promotion_request_id": ids["promotion"],
                "claim_token": claim_token,
                "intake_result": "pending",
            }

    reconciled: list[dict[str, object]] = []

    class Authority:
        async def accept_claimed_intake(self, **kwargs):
            del kwargs
            raise TimeoutError

        async def reconcile_claimed_intake(self, **kwargs):
            reconciled.append(kwargs)
            return authority_service.RecordingMediaOperationResult(
                "reconciliation_required", None
            )

    decision = await worker.process_next_intake(
        repository=Repository(),
        authority=Authority(),
        connection_pool=FakePool(),
    )

    assert decision.status == "reconciliation_required"
    assert reconciled[0]["promotion_request_id"] == ids["promotion"]
    assert reconciled[0]["claim_token"] == claim_token


async def test_media_path_closes_output_before_durable_postprocessing(
    monkeypatch, tmp_path: Path
) -> None:
    ids = _ids()
    claimed = _claimed_media(ids)
    hls_result = _hls_result(tmp_path)

    class Repository:
        async def claim_next_media_work(self, *, conn):
            del conn
            return claimed

        async def load_media_source_registration(self, **kwargs):
            del kwargs
            return _source_registration(ids)

    calls: list[str] = []

    class Authority:
        async def begin_processing(self, **kwargs):
            del kwargs
            calls.append("begin")
            return authority_service.RecordingMediaOperationResult("processing", None)

        async def accept_ingest_completion(self, **kwargs):
            del kwargs
            calls.append("ingest")
            return authority_service.RecordingMediaOperationResult(
                "processing", None, media_id=ids["media"]
            )

        async def accept_output_family(self, **kwargs):
            del kwargs
            calls.append("output")
            return authority_service.RecordingMediaOperationResult(
                "validating",
                None,
                media_id=ids["media"],
                processing_attempt_id=ids["attempt"],
                output_family_id=ids["output_family"],
            )

    class Runner:
        ffmpeg_executable = "/pinned/ffmpeg"

        async def verify_toolchain(self):
            return VerifiedMediaToolchain("v1", "v1", "1" * 64, "1" * 64)

        async def probe(self, path, *, include_timestamp_evidence=False):
            del path, include_timestamp_evidence
            return MediaProbe(
                6.0,
                (VideoStreamProbe("h264", "yuv420p", 0.0),),
                container_names=("mov",),
            )

    class Resolver:
        @asynccontextmanager
        async def open(self, registration):
            del registration
            yield SimpleNamespace(
                local_path=Path("/protected/source"),
                authoritative_size_bytes=188,
            )

    stored_source = StoredRecordingMediaObject(
        "source", "private/source", "application/octet-stream", "e" * 64, 188, "v1"
    )
    stored_family = (
        StoredRecordingMediaObject(
            "index.m3u8",
            "private/index.m3u8",
            "application/vnd.apple.mpegurl",
            "c" * 64,
            64,
            "v1",
        ),
        StoredRecordingMediaObject(
            "segment_00000.ts",
            "private/segment.ts",
            "video/mp2t",
            "d" * 64,
            188,
            "v1",
        ),
    )

    class Storage:
        async def answers(self):
            return True

        async def ingest_source(self, **kwargs):
            del kwargs
            return stored_source

        @asynccontextmanager
        async def open_protected_object(self, **kwargs):
            del kwargs
            yield Path("/private/source")

        async def publish_hls_family(self, **kwargs):
            del kwargs
            return stored_family

    async def fake_hls(**kwargs):
        del kwargs
        return hls_result

    monkeypatch.setattr(worker, "process_recording_media_hls_attempt", fake_hls)

    runtime = worker.RecordingMediaRuntime(
        source_resolver=Resolver(),  # type: ignore[arg-type]
        storage=Storage(),  # type: ignore[arg-type]
        tool_runner=Runner(),  # type: ignore[arg-type]
        work_root=tmp_path,
    )
    decision = await worker.process_next_media_work(
        repository=Repository(),
        authority=Authority(),
        connection_pool=FakePool(),
        runtime=runtime,
    )

    assert decision.status == "validating"
    assert decision.reason_code == "recording_media_output_accepted"
    assert calls == ["begin", "ingest", "output"]


async def test_durable_validation_claim_advances_to_delivery(
    monkeypatch, tmp_path: Path
) -> None:
    ids = _ids()
    claim = _claimed_postprocessing(ids, stage="validation")
    accepted: list[dict[str, object]] = []
    validation_calls: list[dict[str, object]] = []

    class Repository:
        async def claim_next_postprocessing(self, *, conn):
            del conn
            return claim

    class Authority:
        async def accept_validation(self, **kwargs):
            accepted.append(kwargs)
            return authority_service.RecordingMediaOperationResult(
                "validating",
                None,
                media_id=ids["media"],
                processing_attempt_id=ids["attempt"],
                output_family_id=ids["output_family"],
                validation_evidence_id=ids["validation"],
            )

    class Runner:
        ffmpeg_executable = "/pinned/ffmpeg"

        async def verify_toolchain(self):
            return VerifiedMediaToolchain("v1", "v1", "1" * 64, "1" * 64)

        async def probe(self, path, *, include_timestamp_evidence=False):
            del path, include_timestamp_evidence
            return MediaProbe(
                6.0,
                (VideoStreamProbe("h264", "yuv420p", 0.0),),
                container_names=("mov",),
            )

    class Storage:
        async def answers(self):
            return True

        @asynccontextmanager
        async def open_protected_object(self, **kwargs):
            assert kwargs == {
                "storage_locator": "private/media/source",
                "expected_storage_version": "v1",
                "expected_sha256": "e" * 64,
                "expected_byte_count": 188,
            }
            yield Path("/media-owned/ingest")

        @asynccontextmanager
        async def open_protected_hls_family(self, **kwargs):
            del kwargs
            yield tmp_path

    async def fake_validation(**kwargs):
        validation_calls.append(kwargs)
        return _hls_result(tmp_path).validation

    monkeypatch.setattr(worker, "validate_hls_vod_family", fake_validation)
    decision = await worker.process_next_postprocessing(
        repository=Repository(),
        authority=Authority(),
        connection_pool=FakePool(),
        runtime=worker.RecordingMediaRuntime(
            source_resolver=object(),  # type: ignore[arg-type]
            storage=Storage(),  # type: ignore[arg-type]
            tool_runner=Runner(),  # type: ignore[arg-type]
            work_root=tmp_path,
        ),
    )

    assert decision.status == "delivery_pending"
    assert validation_calls[0]["accepted_source_duration_seconds"] == 6.0
    assert accepted[0]["validation_claim_token"] == claim["validation_claim_token"]
    evidence = accepted[0]["evidence"]
    assert isinstance(evidence, authority_service.RecordingMediaReadinessEvidence)
    assert evidence.duration_coherent is True
    assert evidence.timeline_coherent is True


@pytest.mark.parametrize("stage", ("processing", "validation"))
@pytest.mark.parametrize("failed_probe", (1, 2))
@pytest.mark.parametrize(
    "failure_kind",
    ("budget", "timeout", "unknown", "deadline", "deadline_cleanup", "abort_unknown"),
)
async def test_output_probe_failure_reaches_the_worker_authority(
    monkeypatch, tmp_path: Path, stage: str, failed_probe: int, failure_kind: str
) -> None:
    if failure_kind.startswith("deadline"):
        monkeypatch.setattr(
            worker.settings, "recording_media_processing_timeout_seconds", 0.01
        )
    ids = _ids()
    duration = 9000.0
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"\x47" + bytes(187))
    claim = (
        _claimed_media(ids)
        if stage == "processing"
        else _claimed_postprocessing(ids, stage="validation")
    )
    claim["accepted_source_duration_ms"] = int(duration * 1000)
    registration = _source_registration(ids)
    registration["accepted_source_duration_ms"] = int(duration * 1000)
    terminal_calls: list[tuple[str, dict[str, object]]] = []

    def write_family(root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        (root / "index.m3u8").write_text(
            "#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:9000\n"
            "#EXT-X-MEDIA-SEQUENCE:0\n#EXT-X-PLAYLIST-TYPE:VOD\n"
            "#EXT-X-INDEPENDENT-SEGMENTS\n#EXTINF:9000.000000,\n"
            "segment_00000.ts\n#EXT-X-ENDLIST\n",
            encoding="utf-8",
        )
        (root / "segment_00000.ts").write_bytes(b"\x47" + bytes(187))

    class Repository:
        async def claim_next_media_work(self, **kwargs):
            return claim

        async def claim_next_postprocessing(self, **kwargs):
            return claim

        async def load_media_source_registration(self, **kwargs):
            return registration

    class Authority:
        async def begin_processing(self, **kwargs):
            return authority_service.RecordingMediaOperationResult("processing", None)

        async def accept_ingest_completion(self, **kwargs):
            return authority_service.RecordingMediaOperationResult("processing", None)

        async def record_deterministic_failure(self, **kwargs):
            terminal_calls.append(("failed", kwargs))
            return authority_service.RecordingMediaOperationResult("failed", None)

        async def require_reconciliation(self, **kwargs):
            terminal_calls.append(("reconciliation_required", kwargs))
            return authority_service.RecordingMediaOperationResult(
                "reconciliation_required", None
            )

    class Runner:
        ffmpeg_executable = "/pinned/ffmpeg"
        output_probes = 0
        decodes = 0
        cancelled = False

        async def verify_toolchain(self):
            return VerifiedMediaToolchain("v1", "v1", "1" * 64, "1" * 64)

        async def probe(self, path, *, include_timestamp_evidence=False):
            if include_timestamp_evidence:
                self.output_probes += 1
                if self.output_probes == failed_probe:
                    if failure_kind.startswith("deadline"):
                        try:
                            await asyncio.Event().wait()
                        finally:
                            self.cancelled = True
                    if failure_kind == "budget":
                        media_tools._frame_probe_timeout_seconds(duration + 1.0)
                    if failure_kind == "timeout":
                        raise media_tools.RecordingMediaToolFailure(
                            "media_tool_timeout"
                        )
                    if failure_kind == "abort_unknown":
                        raise media_tools.RecordingMediaToolFailure(
                            "media_tool_abort_unconfirmed"
                        )
                    raise RuntimeError("unclassified probe failure")
            return MediaProbe(
                duration,
                (VideoStreamProbe("h264", "yuv420p", 0.0),),
                container_names=("hls" if include_timestamp_evidence else "mov",),
                timestamp_evidence=(
                    MediaTimestampEvidence(1, 0, 1, 0, True, True)
                    if include_timestamp_evidence
                    else None
                ),
            )

        async def run(self, command, *, timeout_seconds):
            if "-hls_segment_filename" in command:
                write_family(Path(command[-1]).parent)
            else:
                self.decodes += 1

    class Storage:
        async def answers(self):
            return True

        async def ingest_source(self, **kwargs):
            return StoredRecordingMediaObject(
                "source",
                "private/source",
                "application/octet-stream",
                "e" * 64,
                188,
                "v1",
            )

        @asynccontextmanager
        async def open_protected_object(self, **kwargs):
            try:
                yield source_path
            finally:
                if failure_kind == "deadline_cleanup" and runner.cancelled:
                    raise RecordingMediaStorageFailure(
                        "failed", "recording_media_storage_object_unavailable"
                    )

        @asynccontextmanager
        async def open_protected_hls_family(self, **kwargs):
            write_family(tmp_path / "durable")
            try:
                yield tmp_path / "durable"
            finally:
                if failure_kind == "deadline_cleanup" and runner.cancelled:
                    raise RecordingMediaStorageFailure(
                        "failed", "recording_media_storage_object_unavailable"
                    )

    class Resolver:
        @asynccontextmanager
        async def open(self, registration):
            yield SimpleNamespace(local_path=source_path)

    runner = Runner()
    run = (
        worker.process_next_media_work
        if stage == "processing"
        else worker.process_next_postprocessing
    )
    decision = await asyncio.wait_for(
        run(
            repository=Repository(),
            authority=Authority(),
            connection_pool=FakePool(),
            runtime=worker.RecordingMediaRuntime(
                source_resolver=Resolver(),  # type: ignore[arg-type]
                storage=Storage(),  # type: ignore[arg-type]
                tool_runner=runner,  # type: ignore[arg-type]
                work_root=tmp_path / "processing",
            ),
        ),
        timeout=1,
    )

    expected_state = "failed" if failure_kind == "budget" else "reconciliation_required"
    expected_reason = (
        "media_duration_exceeds_probe_budget"
        if failure_kind == "budget"
        else "recording_media_claim_timeout"
        if failure_kind.startswith("deadline")
        else "media_tool_abort_unconfirmed"
        if failure_kind == "abort_unknown"
        else "media_tool_timeout"
        if failure_kind == "timeout"
        else "output_probe_failed"
    )
    assert decision.status == expected_state
    assert decision.reason_code == expected_reason
    assert runner.output_probes == failed_probe
    assert runner.decodes == failed_probe - 1
    assert runner.cancelled == failure_kind.startswith("deadline")
    assert len(terminal_calls) == 1
    status, recorded = terminal_calls[0]
    assert status == expected_state
    assert recorded["reason_code"] == expected_reason
    assert recorded["media_id"] == ids["media"]
    assert recorded["attempt_id"] == ids["attempt"]
    assert recorded["validation_claim_token"] == claim.get("validation_claim_token")
    if stage == "processing":
        assert list((tmp_path / "processing").rglob("index.m3u8")) == []


@pytest.mark.parametrize("cleanup_failure", (False, True))
async def test_delivery_claim_deadline_also_bounds_source_materialization(
    monkeypatch, cleanup_failure: bool,
) -> None:
    monkeypatch.setattr(
        worker.settings, "recording_media_processing_timeout_seconds", 0.01
    )
    ids = _ids()
    claim = _claimed_postprocessing(ids, stage="delivery")
    recorded = []
    cancelled = asyncio.Event()

    class Repository:
        async def claim_next_postprocessing(self, **kwargs):
            return claim

    class Authority:
        async def require_reconciliation(self, **kwargs):
            recorded.append(kwargs)
            return authority_service.RecordingMediaOperationResult(
                "reconciliation_required", None
            )

    class Storage:
        async def answers(self):
            return True

        @asynccontextmanager
        async def open_protected_object(self, **kwargs):
            try:
                await asyncio.Event().wait()
                yield Path("unused")
            finally:
                cancelled.set()
                if cleanup_failure:
                    raise RecordingMediaStorageFailure(
                        "failed", "recording_media_storage_object_unavailable"
                    )

    decision = await asyncio.wait_for(
        worker.process_next_postprocessing(
            repository=Repository(),
            authority=Authority(),
            connection_pool=FakePool(),
            runtime=SimpleNamespace(storage=Storage()),
        ),
        timeout=1,
    )
    assert decision.status == "reconciliation_required"
    assert decision.reason_code == "recording_media_claim_timeout"
    assert cancelled.is_set()
    assert len(recorded) == 1
    assert recorded[0]["validation_claim_token"] == claim["validation_claim_token"]


async def test_durable_delivery_claim_marks_media_ready(monkeypatch) -> None:
    ids = _ids()
    claim = _claimed_postprocessing(ids, stage="delivery")
    accepted: list[dict[str, object]] = []
    delivery_calls: list[dict[str, object]] = []
    ingest_checks: list[dict[str, object]] = []

    class Repository:
        async def claim_next_postprocessing(self, *, conn):
            del conn
            return claim

    class Authority:
        async def accept_ready(self, **kwargs):
            accepted.append(kwargs)
            return authority_service.RecordingMediaOperationResult("ready", None)

    async def fake_delivery(**kwargs):
        delivery_calls.append(kwargs)

    class Storage:
        async def answers(self):
            return True

        @asynccontextmanager
        async def open_protected_object(self, **kwargs):
            ingest_checks.append(kwargs)
            yield Path("/media-owned/ingest")

    monkeypatch.setattr(worker, "_prove_delivery_readiness", fake_delivery)
    decision = await worker.process_next_postprocessing(
        repository=Repository(),
        authority=Authority(),
        connection_pool=FakePool(),
        runtime=SimpleNamespace(storage=Storage()),  # type: ignore[arg-type]
    )

    assert decision.status == "ready"
    assert ingest_checks == [
        {
            "storage_locator": "private/media/source",
            "expected_storage_version": "v1",
            "expected_sha256": "e" * 64,
            "expected_byte_count": 188,
        }
    ]
    assert delivery_calls[0]["output_family_id"] == ids["output_family"]
    assert accepted[0]["validation_evidence_id"] == ids["validation"]
    assert accepted[0]["validation_claim_token"] == claim["validation_claim_token"]
    evidence = accepted[0]["evidence"]
    assert isinstance(
        evidence, authority_service.RecordingMediaDeliveryReadinessEvidence
    )
    evidence.validate()


async def test_closed_attempt_delivery_rejection_records_failure_without_claim() -> (
    None
):
    ids = _ids()
    row = _claimed_media(ids)
    calls: list[dict[str, object]] = []

    class Authority:
        async def record_deterministic_failure(self, **kwargs):
            calls.append(kwargs)
            return authority_service.RecordingMediaOperationResult("failed", None)

    decision = await worker._record_terminal_problem(
        row=row,
        reason_code="recording_media_delivery_rejected",
        outcome="rejected",
        failure_stage="delivery",
        attempt_closed=True,
        repository=object(),
        authority=Authority(),
        connection_pool=FakePool(),
    )

    assert decision.status == "failed"
    assert calls[0]["claim_token"] is None
    assert calls[0]["failure_stage"] == "delivery"


@pytest.mark.parametrize("storage_present", [True, False])
async def test_cleanup_claim_executes_idempotent_storage_absence(
    storage_present: bool,
) -> None:
    media_id = str(uuid4())
    cleanup_id = str(uuid4())
    claim_token = str(uuid4())
    finishes: list[dict[str, object]] = []

    class Repository:
        async def claim_next_media_cleanup(self, *, conn):
            del conn
            return {
                "cleanup_obligation_id": cleanup_id,
                "media_asset_id": media_id,
                "cleanup_claim_token": claim_token,
            }

        async def finish_media_cleanup(self, **kwargs):
            finishes.append(kwargs)
            return {
                "cleanup_obligation_id": cleanup_id,
                "media_asset_id": media_id,
                "cleanup_state": "succeeded",
            }

    class Storage:
        async def delete_media(self, *, media_id: str) -> bool:
            return storage_present

    decision = await worker.process_next_cleanup(
        repository=Repository(),
        connection_pool=FakePool(),
        runtime=SimpleNamespace(storage=Storage()),  # type: ignore[arg-type]
    )

    assert decision.status == "cleanup_succeeded"
    assert finishes[0]["succeeded"] is True
    assert finishes[0]["claim_token"] == claim_token


async def test_cleanup_failure_enters_reconciliation_without_losing_fence() -> None:
    media_id = str(uuid4())
    cleanup_id = str(uuid4())
    claim_token = str(uuid4())
    finishes: list[dict[str, object]] = []

    class Repository:
        async def claim_next_media_cleanup(self, *, conn):
            del conn
            return {
                "cleanup_obligation_id": cleanup_id,
                "media_asset_id": media_id,
                "cleanup_claim_token": claim_token,
            }

        async def finish_media_cleanup(self, **kwargs):
            finishes.append(kwargs)
            return {
                "cleanup_obligation_id": cleanup_id,
                "media_asset_id": media_id,
                "cleanup_state": "reconciliation_required",
            }

    class Storage:
        async def delete_media(self, *, media_id: str) -> bool:
            raise RecordingMediaStorageFailure(
                "reconciliation_required",
                "recording_media_cleanup_storage_unknown",
            )

    decision = await worker.process_next_cleanup(
        repository=Repository(),
        connection_pool=FakePool(),
        runtime=SimpleNamespace(storage=Storage()),  # type: ignore[arg-type]
    )

    assert decision.status == "reconciliation_required"
    assert finishes[0]["succeeded"] is False
    assert finishes[0]["claim_token"] == claim_token
