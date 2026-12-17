"""Test processor eligibility, storage outcomes and recovery after worker interruptions."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import errno
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import psycopg
import psycopg_pool
import pytest

from app.config import Settings, settings
from app.services import gathering_recording_artifact_validation_service as validation
from app.services import gathering_recording_artifact_worker as artifact_worker
from app.services import gathering_recording_media_storage as media_storage
from app.services import gathering_recording_media_worker as media_worker
from app.services import gathering_recording_worker as evidence_worker
from app.services import recording_lifecycle_invariant as invariant
from app.services.gathering_recording_artifact_source_resolver import (
    ProtectedSourceFetchFailure,
)
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
)
from app.services.recording_processors import processors, tell_to_stop
from app.services.recording_source_object_storage import (
    RecordingSourceObjectStorageError,
)
from tests import test_canonical_recording_provider_evidence_rp2i as evidence_step
from tests._recording_media_object_store_support import (
    InMemoryRecordingMediaObjectStore,
)
from tests.test_canonical_recording_artifact_validation_rp3i import (
    _descriptor,
    _Fetcher,
    _Inspector,
    _inspection,
    _service,
)
from tests.test_recording_media_transient_retry import _local_environment


pytestmark = pytest.mark.anyio("asyncio")


# -- only a tool that judged the recording may condemn it ---------------------

PROBE = (
    '{"streams":[{"index":0,"codec_type":"video","codec_name":"h264"}],'
    '"format":{"format_name":"mov,mp4","nb_streams":"1","duration":"1.0"}}'
)


def _inspector(tmp_path: Path, *, probe: str, decode: str):
    """Two real programs that answer like the pinned tools and then do this."""

    paths = {}
    for name, act in (("ffmpeg", decode), ("ffprobe", probe)):
        path = tmp_path / name
        path.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "-version" ]; then\n'
            f'  echo "{name} version 8.1.1 Copyright"\n'
            '  echo "configuration: --synthetic"\n'
            "  exit 0\n"
            "fi\n"
            f"{act}\n"
        )
        path.chmod(0o755)
        paths[name] = str(path)
    return validation.PinnedFfmpegArtifactSourceInspector(
        validation.PinnedFfmpegBuild(
            ffmpeg_executable=paths["ffmpeg"],
            ffprobe_executable=paths["ffprobe"],
            expected_version="8.1.1",
            expected_configuration_sha256=validation.hashlib.sha256(
                b"configuration: --synthetic"
            ).hexdigest(),
        )
    )


ANSWERS = f"echo '{PROBE}'"


def _says(code: int) -> str:
    """ffprobe ends with 1 and tells in its answer what went wrong."""

    error = '{"error":{"code":%d,"string":"synthetic"}}' % code
    return f"echo '{error}'; exit 1"


@pytest.mark.parametrize(
    ("probe", "decode"),
    [
        ("kill -9 $$", "exit 0"),
        ("exit 1", "exit 0"),
        ("echo '[]'; exit 1", "exit 0"),
        # The working copy is gone, and memory was refused.
        (_says(-2), "exit 0"),
        (_says(-12), "exit 0"),
        (ANSWERS, "kill -9 $$"),
        (ANSWERS, "kill -15 $$"),
        (ANSWERS, "exit 1"),
        # What ffmpeg 8.1.1 ends with when the machine is what fails: a thread,
        # a permission, memory, an argument, reading, a file, a signal.
        *((ANSWERS, f"exit {code}") for code in (221, 243, 244, 234, 251, 254, 255)),
    ],
)
async def test_a_tool_the_machine_stopped_never_condemns_the_recording(
    tmp_path, probe, decode
):
    inspector = _inspector(tmp_path, probe=probe, decode=decode)
    with pytest.raises(validation.InspectionRetryable) as raised:
        await inspector.inspect(tmp_path / "recording")
    assert raised.value.reason_code == "artifact_validation_tool_interrupted"


@pytest.mark.parametrize(
    ("probe", "decode", "reason"),
    [
        (_says(-1094995529), "exit 0", "artifact_source_probe_rejected"),
        (ANSWERS, "exit 183", "artifact_source_decode_rejected"),
        (ANSWERS, "exit 69", "artifact_source_decode_rejected"),
    ],
    ids=("probe", "decode", "decode_gave_up"),
)
async def test_a_tool_that_judged_the_file_is_still_believed(
    tmp_path, probe, decode, reason
):
    inspector = _inspector(tmp_path, probe=probe, decode=decode)
    with pytest.raises(validation.InspectionRejected) as raised:
        await inspector.inspect(tmp_path / "recording")
    assert raised.value.reason_code == reason


async def test_a_stopped_verification_leaves_no_tool_running(tmp_path):
    started = tmp_path / "pid"
    inspector = _inspector(
        tmp_path, probe=ANSWERS, decode=f"echo $$ > {started}; exec sleep 300"
    )
    work = asyncio.create_task(inspector.inspect(tmp_path / "recording"))
    while not (started.exists() and started.read_text().strip()):
        await asyncio.sleep(0.01)
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    with pytest.raises(ProcessLookupError):
        os.kill(int(started.read_text()), 0)


# -- one heavy job at a time ----------------------------------------------------


class _Connections:
    """A pool that remembers whether a claim was kept or undone."""

    def __init__(self) -> None:
        self.log: list[str] = []

    @asynccontextmanager
    async def connection(self):
        yield self

    async def commit(self) -> None:
        self.log.append("kept")

    async def rollback(self) -> None:
        self.log.append("undone")


def _artifact_work(monkeypatch, kind: str) -> tuple[_Connections, list[str]]:
    done: list[str] = []

    async def claim(**_):
        return {"work_kind": kind, "artifact_state": "review_pending"}

    async def process(**_):
        with processors() as free:
            done.append("shared" if free else "alone")
        return artifact_worker.RecordingArtifactWorkerDecision("completed", "done")

    async def answers():
        return True

    monkeypatch.setattr(
        artifact_worker,
        "_artifact_repository",
        lambda: SimpleNamespace(claim_next_artifact_work=claim),
    )
    monkeypatch.setattr(artifact_worker, "_process_claimed_work", process)
    monkeypatch.setattr(artifact_worker, "_storage_answers", answers)
    return _Connections(), done


async def test_a_full_decode_waits_unclaimed_for_the_processors(monkeypatch):
    connections, done = _artifact_work(monkeypatch, "source_validation")
    with processors() as free:
        assert free
        decision = await artifact_worker.process_next_artifact_work(
            connection_pool=connections
        )
    assert (decision.status, done, connections.log) == ("idle", [], ["undone"])
    # And it has them to itself once the other step is through.
    await artifact_worker.process_next_artifact_work(connection_pool=connections)
    assert (done, connections.log) == (["alone"], ["undone", "kept"])


async def test_work_that_is_no_decode_is_not_held_up(monkeypatch):
    connections, done = _artifact_work(monkeypatch, "review_policy")
    with processors():
        await artifact_worker.process_next_artifact_work(connection_pool=connections)
    assert (done, connections.log) == (["alone"], ["kept"])


async def test_the_media_step_claims_nothing_while_a_decode_goes_on(monkeypatch):
    taken: list[str] = []

    async def nothing(**_):
        return media_worker.RecordingMediaWorkerDecision("idle", "idle")

    def step(name):
        async def take(**_):
            with processors() as free:
                taken.append(name if not free else f"{name} unprotected")
            return await nothing()

        return take

    async def recovered(**_):
        taken.append("recovered")

    monkeypatch.setattr(media_worker, "_recover_stale", recovered)
    monkeypatch.setattr(media_worker, "process_next_intake", nothing)
    monkeypatch.setattr(media_worker, "process_next_cleanup", nothing)
    monkeypatch.setattr(media_worker, "process_next_media_work", step("processing"))
    monkeypatch.setattr(media_worker, "process_next_postprocessing", step("check"))
    with processors():
        await media_worker.run_once(repository=object())
    assert taken == ["recovered"]
    await media_worker.run_once(repository=object())
    assert taken == ["recovered", "recovered", "processing", "check"]


def test_the_processors_are_free_again_whatever_the_work_came_to():
    with pytest.raises(RuntimeError), processors() as free:
        assert free
        raise RuntimeError("synthetic")
    with processors() as first, processors() as second:
        assert (first, second) == (True, False)
    with processors() as free:
        assert free


# -- what one answer from the store proves ------------------------------------


def _answer(outcome: str, reason: str) -> ProtectedSourceFetchFailure:
    return ProtectedSourceFetchFailure(outcome, reason)


@pytest.mark.parametrize(
    ("reason", "final_reason"),
    [
        (
            "artifact_source_object_storage_not_authorized",
            "artifact_source_access_refused",
        ),
        (
            "artifact_source_conclusively_absent",
            "artifact_source_absent_though_delivered",
        ),
    ],
)
async def test_a_refusal_or_an_absence_is_asked_about_again(
    tmp_path, reason, final_reason
):
    source = tmp_path / "recording"
    source.write_bytes(b"recording" * 100)
    service = _service(
        _Fetcher(source, failure=_answer("rejected", reason)), _Inspector()
    )
    seen = [
        await service.validate(_descriptor(), attempt_number=n, maximum_attempts=3)
        for n in (1, 2, 3)
    ]
    assert [result.outcome for result in seen] == [
        "retryable",
        "retryable",
        "reconciliation_required",
    ]
    assert {result.reason_code for result in seen} == {final_reason}


async def test_an_absence_at_the_closing_look_is_no_verdict_either(tmp_path):
    source = tmp_path / "recording"
    source.write_bytes(b"recording" * 100)
    fetcher = _Fetcher(source)
    observe, looks = fetcher.observe, 0

    async def gone_the_second_time(descriptor, material):
        nonlocal looks
        looks += 1
        if looks == 2:
            raise _answer("rejected", "artifact_source_conclusively_absent")
        return await observe(descriptor, material)

    fetcher.observe = gone_the_second_time
    result = await _service(fetcher, _Inspector(_inspection())).validate(
        _descriptor(), attempt_number=1, maximum_attempts=3
    )
    assert looks == 2
    assert (result.outcome, result.reason_code) == (
        "retryable",
        "artifact_source_absent_though_delivered",
    )


@pytest.mark.parametrize("status", ("missing", "deleted"))
async def test_the_providers_own_word_that_a_file_is_gone_is_final(tmp_path, status):
    source = tmp_path / "recording"
    source.write_bytes(b"recording" * 100)
    result = await _service(_Fetcher(source), _Inspector()).validate(
        _descriptor(source_evidence_status=status), attempt_number=1, maximum_attempts=3
    )
    assert (result.outcome, result.reason_code) == (
        "rejected",
        "artifact_source_conclusively_absent",
    )


# -- the question before a try -------------------------------------------------


@pytest.mark.parametrize(
    ("row", "asks"),
    [
        ({"work_kind": "source_validation"}, True),
        (
            {"work_kind": "retention_policy", "artifact_state": "retention_pending"},
            True,
        ),
        (
            {"work_kind": "retention_policy", "artifact_state": "validation_rejected"},
            False,
        ),
        ({"work_kind": "review_policy", "artifact_state": "review_pending"}, False),
        ({"work_kind": "source_cleanup"}, True),
    ],
)
def test_only_work_that_needs_the_bucket_waits_for_it(row, asks):
    assert artifact_worker._reads_the_bucket(row) is asks


async def test_a_missing_setting_is_not_mistaken_for_a_silent_store(monkeypatch):
    def refuses():
        raise RecordingSourceObjectStorageError("reconciliation_required", "unset")

    monkeypatch.setattr(artifact_worker, "_source_bucket", refuses)
    monkeypatch.setattr(settings, "recording_source_storage_backend", "s3")
    assert await artifact_worker._storage_answers() is True
    # Files on a local disk are not asked about at all.
    monkeypatch.setattr(settings, "recording_source_storage_backend", "filesystem")
    monkeypatch.setattr(artifact_worker, "_source_bucket", None)
    assert await artifact_worker._storage_answers() is True


# -- a database that is away ----------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [
        psycopg.OperationalError("gone"),
        psycopg.errors.AdminShutdown("restarting"),
        psycopg.errors.DeadlockDetected("deadlock"),
        psycopg_pool.PoolTimeout("no connection"),
    ],
    ids=lambda failure: type(failure).__name__,
)
async def test_a_step_is_taken_again_until_the_database_is_back(monkeypatch, failure):
    slept: list[float] = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(media_worker.asyncio, "sleep", sleep)
    answers = iter([failure, RuntimeError("wrapped"), "decided"])

    async def step():
        answer = next(answers)
        if isinstance(answer, RuntimeError):
            # As an adapter does: its own failure, caused by the database.
            raise answer from failure
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert await media_worker._wait_out_database(step) == "decided"
    assert slept == [1.0, 3.0]


async def test_the_wait_for_a_database_ends_and_other_failures_get_none(monkeypatch):
    slept: list[float] = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(media_worker.asyncio, "sleep", sleep)

    def always(failure):
        async def step():
            raise failure

        return step

    with pytest.raises(psycopg.OperationalError):
        await media_worker._wait_out_database(always(psycopg.OperationalError("gone")))
    assert 300 < sum(slept) < 600
    slept.clear()
    for failure in (
        psycopg.errors.CheckViolation("illegal transition"),
        media_worker.RecordingMediaWorkerError("recording_media_lineage_missing"),
    ):
        with pytest.raises(type(failure)):
            await media_worker._wait_out_database(always(failure))
    assert slept == []


async def test_evidence_the_database_broke_off_is_read_again_and_not_given_up():
    """Before completion the same fault used to leave the recording for a person."""

    repository = evidence_step._WorkerRepository([evidence_step._queue_row()])

    class Authority:
        async def handle_normalized_provider_evidence(self, **_):
            raise psycopg.OperationalError("gone")

    decision = await evidence_worker.process_next_recording_evidence(
        repository=repository,
        authority=Authority(),
        connection_pool=evidence_step._FakePool(),
    )
    assert decision.status == "retry_wait"


# -- what a stopped worker leaves behind ---------------------------------------


def test_only_what_no_claim_can_still_use_is_removed(tmp_path):
    leases = tmp_path / "recording_media_leases"
    outside = tmp_path / "elsewhere"
    for directory in (leases / "old", leases / "new", outside):
        directory.mkdir(parents=True)
        (directory / "video").write_bytes(b"x")
    (leases / "link").symlink_to(outside, target_is_directory=True)
    # A lesson's directory that is itself a link leads out of the volume as well.
    family = tmp_path.with_name(f"{tmp_path.name}_outside") / "attempt"
    family.mkdir(parents=True)
    (tmp_path / "recording_media_hls").mkdir()
    (tmp_path / "recording_media_hls" / "lesson").symlink_to(
        family.parent, target_is_directory=True
    )
    hour_ago = time.time() - 3600
    for directory in (leases / "old", outside, family):
        os.utime(directory, (hour_ago, hour_ago))
    assert media_worker._remove_abandoned_files(tmp_path, older_than_seconds=1800) == 1
    assert sorted(path.name for path in leases.iterdir()) == ["link", "new"]
    assert (outside / "video").exists()
    assert family.exists()
    assert (
        media_worker._remove_abandoned_files(
            tmp_path / "never made", older_than_seconds=1
        )
        == 0
    )


async def test_a_lease_whose_work_was_stopped_is_closed_without_reading_again(tmp_path):
    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    source = tmp_path / "recording"
    source.write_bytes(b"recording" * 100)
    media = "11111111-1111-4111-8111-111111111111"
    stored = await storage.ingest_source(
        media_id=media,
        source_path=source,
        expected_sha256=validation.hashlib.sha256(source.read_bytes()).hexdigest(),
        expected_byte_count=source.stat().st_size,
    )
    reads: list[str] = []
    read = store.iter_object

    def counted(key):
        reads.append(key)
        return read(key)

    store.iter_object = counted
    with pytest.raises(asyncio.CancelledError):
        async with storage.open_protected_object(
            storage_locator=stored.storage_locator
        ):
            raise asyncio.CancelledError
    assert len(reads) == 1
    assert list((tmp_path / "work" / "recording_media_leases").iterdir()) == []


@pytest.mark.parametrize("lease", ("recording", "video"))
async def test_a_stop_while_a_lease_closes_leaves_no_files(
    tmp_path, monkeypatch, lease
):
    """Closing hashes gigabytes, so a stop is likely to land right there."""

    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    media, attempt = (
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
    )
    family = tmp_path / "family"
    family.mkdir()
    (family / "index.m3u8").write_bytes(b"#EXTM3U\n")
    await storage.publish_hls_family(
        media_id=media,
        attempt_id=attempt,
        source_directory=family,
        members=(("index.m3u8", "application/vnd.apple.mpegurl"),),
    )
    (locator,) = [key.removeprefix("recording-media/") for key in store.keys()]
    opened = {
        "recording": lambda: storage.open_protected_object(storage_locator=locator),
        "video": lambda: storage.open_protected_hls_family(
            media_id=media, attempt_id=attempt
        ),
    }[lease]
    reading = {"recording": "_hash_file", "video": "_local_inventory"}[lease]
    real, closing, may_go_on = (
        getattr(media_storage, reading),
        threading.Event(),
        threading.Event(),
    )

    async def use_the_lease():
        async with opened():

            def slowly(path):
                closing.set()
                may_go_on.wait(10)
                return real(path)

            monkeypatch.setattr(media_storage, reading, slowly)

    work = asyncio.create_task(use_the_lease())
    await asyncio.to_thread(closing.wait, 10)
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    may_go_on.set()
    assert list((tmp_path / "work" / "recording_media_leases").iterdir()) == []


def test_what_ended_first_decides_what_a_stopped_claim_is():
    class Deadline:
        def __init__(self, expired: bool) -> None:
            self.expired = lambda: expired

    def meaning(*, cause=None, failed=None, expired=False):
        stop = asyncio.CancelledError()
        stop.__cause__ = cause
        work = media_worker._LeasedWork()
        work.failure = failed
        return media_worker._claim_failure(stop, deadline=Deadline(expired), work=work)

    unconfirmed = media_worker.RecordingMediaToolFailure("media_tool_abort_unconfirmed")
    damaged = media_worker.RecordingMediaHlsFailure("hls_timeline_incoherent")
    orderly = ("recording_media_worker_stopped", "interrupted")
    assert meaning() == orderly
    assert meaning(failed=asyncio.CancelledError()) == orderly
    # A claim that has run out is unknown execution, whoever says so first.
    assert meaning(expired=True) == (
        "recording_media_claim_timeout",
        "reconciliation_required",
    )
    # Nobody knows what a tool that was not seen to end may still write.
    assert meaning(cause=unconfirmed) == (
        "media_tool_abort_unconfirmed",
        "reconciliation_required",
    )
    # A lesson that had already failed does not get a new try from a release.
    assert meaning(failed=damaged) == ("hls_timeline_incoherent", "failed")


@pytest.mark.parametrize("worker", (artifact_worker, media_worker))
@pytest.mark.parametrize("fails", (False, True))
async def test_a_stop_that_was_lost_in_the_last_step_still_ends_the_worker(
    monkeypatch, worker, fails
):
    """`asyncio.wait_for` drops a stop that comes together with the answer."""

    beats, waiting = 0, asyncio.Event()

    async def loses_it(**_):
        nonlocal beats
        beats += 1
        waiting.set()
        with suppress(asyncio.CancelledError):
            await asyncio.Event().wait()
        if fails:
            raise RuntimeError("synthetic")
        return media_worker.RecordingMediaWorkerRun()

    monkeypatch.setattr(worker, "run_once", loses_it)
    loop = asyncio.create_task(
        worker._poll_loop(poll_interval_seconds=3600, batch_size=1)
    )
    await waiting.wait()
    tell_to_stop(loop)
    done, _ = await asyncio.wait({loop}, timeout=10)
    assert (len(done), beats) == (1, 1)


async def test_a_stop_that_was_lost_in_a_decision_is_heeded_right_after_it():

    connections, decided = _Connections(), []

    async def decides(_conn):
        tell_to_stop(asyncio.current_task())
        with suppress(asyncio.CancelledError):
            await asyncio.sleep(0)
        decided.append("decided")

    async def loads(*, artifact_id, conn):
        await decides(conn)
        return {"artifact_id": artifact_id}

    for step in (
        media_worker._authority_result(decides, connection_pool=connections),
        artifact_worker._load_descriptor_basis(
            artifact_id="a",
            repository=SimpleNamespace(load_protected_output_descriptor=loads),
            connection_pool=connections,
        ),
    ):
        work = asyncio.create_task(step)
        with pytest.raises(asyncio.CancelledError):
            await work
    assert (decided, connections.log) == (["decided"] * 2, ["kept"] * 2)


async def test_after_a_lost_stop_nothing_more_is_claimed(monkeypatch):
    connections, done = _artifact_work(monkeypatch, "review_policy")

    async def claims(**_):
        raise AssertionError("claimed")

    async def begins(take):
        tell_to_stop(asyncio.current_task())
        with suppress(asyncio.CancelledError):
            await asyncio.sleep(0)
        await take()

    for take in (
        lambda: artifact_worker.process_next_artifact_work(connection_pool=connections),
        lambda: media_worker.process_next_media_work(
            repository=SimpleNamespace(claim_next_media_work=claims),
            connection_pool=connections,
        ),
        lambda: media_worker.process_next_postprocessing(
            repository=SimpleNamespace(claim_next_postprocessing=claims),
            connection_pool=connections,
        ),
    ):
        work = asyncio.create_task(begins(take))
        with pytest.raises(asyncio.CancelledError):
            await work
    assert (connections.log, done) == ([], [])


async def test_a_library_that_cancels_for_its_own_reasons_ends_no_worker(monkeypatch):
    """Only a stop that was asked for may end a worker for good."""

    beats = 0

    async def is_cancelled_by_a_library(**_):
        nonlocal beats
        beats += 1
        asyncio.current_task().cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.sleep(0)
        if beats == 3:
            raise KeyboardInterrupt

    async def at_once(_seconds):
        return None

    monkeypatch.setattr(artifact_worker, "run_once", is_cancelled_by_a_library)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(
        artifact_worker.asyncio,
        "sleep",
        lambda seconds: at_once(seconds) if seconds else real_sleep(0),
    )
    with pytest.raises(KeyboardInterrupt):
        await artifact_worker._poll_loop(poll_interval_seconds=1, batch_size=1)
    assert beats == 3


async def test_a_short_step_comes_to_its_end_before_the_stop_goes_on():
    reached, may_go_on, ended = asyncio.Event(), asyncio.Event(), []

    async def step():
        reached.set()
        await may_go_on.wait()
        ended.append("written")
        return "result"

    work = asyncio.create_task(media_worker._finish(step()))
    await reached.wait()
    work.cancel()
    await asyncio.sleep(0)
    assert not work.done()
    may_go_on.set()
    with pytest.raises(asyncio.CancelledError):
        await work
    assert ended == ["written"]
    assert await media_worker._finish(step()) == "result"


def test_a_full_disk_says_its_name():
    full = OSError(errno.ENOSPC, "No space left on device", "/data/protected")
    assert media_worker._failure_meaning(full) == (
        "recording_media_worker_enospc",
        "reconciliation_required",
    )
    assert media_worker._failure_meaning(OSError("unknown")) == (
        "recording_media_worker_processing_error",
        "reconciliation_required",
    )


# -- limits ---------------------------------------------------------------------


def test_the_first_step_holds_a_two_hour_recording(monkeypatch):
    _local_environment(monkeypatch)
    limits = Settings(_env_file=None)
    assert limits.recording_artifact_validation_timeout_seconds == 120 * 15
    # The download and the checksums of three gigabytes, at fifteen megabytes a
    # second, fit between the decode limit and the moment the claim is taken back.
    margin = (
        limits.recording_artifact_stale_lock_seconds
        - limits.recording_artifact_validation_timeout_seconds
        - artifact_worker.CLAIM_CLOSING_SECONDS
    )
    assert margin * 15 > 3 * 1024 * 2


def test_both_steps_wait_by_the_same_rule(monkeypatch):
    _local_environment(monkeypatch)
    limits = Settings(_env_file=None)
    assert (
        limits.recording_artifact_transient_retry_seconds
        == limits.recording_media_transient_retry_seconds
        == 600
    )
    assert limits.recording_artifact_validation_max_attempts == (
        media_worker.AUTOMATIC_TRIES
    )


def test_no_wait_between_tries_is_refused(monkeypatch):
    _local_environment(monkeypatch)
    for name, value in {
        "RUN_RECORDING_ARTIFACT_RUNTIME": "true",
        "RECORDING_ARTIFACT_EXPECTED_TOOL_VERSION": "8.1.1",
        "RECORDING_ARTIFACT_EXPECTED_TOOL_CONFIGURATION_SHA256": "a" * 64,
        "RECORDING_ARTIFACT_SOURCE_ROOT": "/synthetic",
    }.items():
        monkeypatch.setenv(name, value)
    assert Settings(_env_file=None).recording_artifact_worker_enabled
    monkeypatch.setenv("RECORDING_ARTIFACT_TRANSIENT_RETRY_SECONDS", "0")
    with pytest.raises(ValueError, match="positive worker, retry"):
        Settings(_env_file=None)


def test_the_check_by_hand_uses_the_shipped_limit(monkeypatch):
    _local_environment(monkeypatch)
    limits = Settings(_env_file=None)
    assert invariant.MINIMUM_SECONDS == limits.minimum_auto_publish_seconds
    assert limits.gathering_replay_auto_publication_enabled is True
