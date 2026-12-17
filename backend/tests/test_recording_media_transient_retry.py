"""Known transient storage failures: waited out, recognised and never confused.

The database side of the same rule is in
``test_recording_media_transient_retry_db.py``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.config import Settings, settings
from app.db import RUNTIME_DB_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS
from app.services import gathering_recording_artifact_worker as artifact_worker
from app.services import gathering_recording_media_source_resolver as media_resolver
from app.services import gathering_recording_media_worker as worker
from app.services import hls_playback_tokens
from app.services import recording_media_hls as hls
from app.services import recording_object_store_retry as repeating
from app.services import recording_media_tool_runner as tools
from app.services.gathering_recording_artifact_source_resolver import (
    ProtectedSourceFetchFailure,
)
from app.services.gathering_recording_media_source_resolver import (
    RecordingMediaSourceFailure,
)
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
    RecordingMediaStorageFailure,
)
from app.services.recording_object_store_retry import (
    RetryingRecordingObjectStore,
)
from app.services.recording_source_object_storage import (
    RecordingSourceObjectStorageError,
)
from tests._recording_media_object_store_support import (
    InMemoryRecordingMediaObjectStore,
)
from tests.test_canonical_recording_media_config_rp4i import (
    _enabled,
    _local_environment,
)
from tests.test_canonical_recording_media_worker_rp4i import (
    FakePool,
    _claimed_media,
    _claimed_postprocessing,
    _ids,
)
from tests.test_recording_source_object_storage_p8a3 import (
    BUCKET,
    SECRET_ACCESS_KEY,
    SOURCE_BYTES,
    _coordinates,
    _descriptor,
    _mock_client,
    _use_object_storage,
)


pytestmark = pytest.mark.anyio("asyncio")

KEY = "recording-media/lesson/source/original"
BODY = bytes(range(256)) * 9000  # more than two download chunks


def _transient() -> RecordingSourceObjectStorageError:
    return RecordingSourceObjectStorageError(
        "retryable", "artifact_source_object_storage_temporarily_unavailable"
    )


def _refused() -> RecordingSourceObjectStorageError:
    return RecordingSourceObjectStorageError(
        "rejected", "artifact_source_conclusively_absent"
    )


class Waits:
    """Waits that are recorded and move a clock instead of passing."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.taken: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.taken.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now

    def around(self, store) -> RetryingRecordingObjectStore:
        return RetryingRecordingObjectStore(
            store, sleep=self.sleep, clock=self.clock
        )


class Scripted(InMemoryRecordingMediaObjectStore):
    """Raises the scripted failures, one per call, then behaves."""

    def __init__(self, *failures, break_stream_at: tuple[int, ...] = ()) -> None:
        super().__init__()
        self.failures = list(failures)
        self.break_stream_at = break_stream_at  # one chunk number per pass
        self.calls = 0
        self.bodies: list[bytes] = []

    def _next(self) -> None:
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)

    async def head_object(self, object_key):
        self._next()
        return await super().head_object(object_key)

    async def get_object_bytes(self, object_key, *, byte_range=None):
        self._next()
        return await super().get_object_bytes(object_key, byte_range=byte_range)

    async def list_prefix(self, prefix):
        self._next()
        return await super().list_prefix(prefix)

    async def delete_object(self, object_key):
        self._next()
        await super().delete_object(object_key)

    async def put_object(self, object_key, *, source_path, content_type):
        self.bodies.append(source_path.read_bytes())
        self._next()
        return await super().put_object(
            object_key, source_path=source_path, content_type=content_type
        )

    async def iter_object(self, object_key):
        """Cut differently every time, so no two passes meet at a boundary."""

        size = (1024 * 1024, 700_001, 999_983)[self.calls % 3]
        breaks = dict(enumerate(self.break_stream_at)).get(self.calls)
        self.calls += 1
        content = self.content(object_key)
        for sent, start in enumerate(range(0, len(content), size), start=1):
            yield content[start : start + size]
            if sent == breaks:
                raise self.failures.pop(0)


async def _stored(store, tmp_path, body=BODY, key=KEY):
    path = tmp_path / "body"
    path.write_bytes(body)
    await InMemoryRecordingMediaObjectStore.put_object(
        store, key, source_path=path, content_type="application/octet-stream"
    )
    return path


# -- one operation, repeated inside its attempt ------------------------------


@pytest.mark.parametrize(
    "operation",
    [
        lambda store, path: store.head_object(KEY),
        lambda store, path: store.get_object_bytes(KEY, byte_range=(0, 9)),
        lambda store, path: store.list_prefix("recording-media/"),
        lambda store, path: store.put_object(
            KEY, source_path=path, content_type="application/octet-stream"
        ),
    ],
)
async def test_a_transient_answer_is_repeated_and_any_other_is_not(tmp_path, operation):
    waits, store = Waits(), Scripted(_transient(), _transient())
    path = await _stored(store, tmp_path)
    assert await operation(waits.around(store), path)
    assert (store.calls, waits.taken) == (3, [1.0, 3.0])

    for final in (
        _refused(),
        RecordingSourceObjectStorageError("reconciliation_required", "unreadable"),
    ):
        waits, store = Waits(), Scripted(final)
        path = await _stored(store, tmp_path)
        with pytest.raises(RecordingSourceObjectStorageError) as raised:
            await operation(waits.around(store), path)
        assert raised.value is final
        assert (store.calls, waits.taken) == (1, [])


async def test_the_last_failure_stands_unchanged_when_the_waits_are_spent():
    failures = [_transient() for _ in range(20)]
    waits, store = Waits(), Scripted(*failures)
    with pytest.raises(RecordingSourceObjectStorageError) as raised:
        await waits.around(store).head_object(KEY)
    assert waits.taken == [1.0, 3.0, 9.0, 27.0, 60.0]
    assert raised.value is failures[5]


async def test_a_store_that_hangs_cannot_take_its_read_timeout_six_times():
    waits = Waits()

    class Hanging(Scripted):
        async def head_object(self, object_key):
            waits.now += 300  # the client's own read timeout
            return await super().head_object(object_key)

    store = Hanging(*(_transient() for _ in range(20)))
    with pytest.raises(RecordingSourceObjectStorageError):
        await waits.around(store).head_object(KEY)
    assert store.calls == 2


async def test_a_slow_download_that_moves_forward_keeps_its_repeats(tmp_path):
    """Two drops four minutes apart are two drops, not one long silence."""

    waits = Waits()

    class Slow(Scripted):
        async def iter_object(self, object_key):
            async for chunk in super().iter_object(object_key):
                waits.now += 240
                yield chunk

    store = Slow(_transient(), _transient(), break_stream_at=(2, 5))
    await _stored(store, tmp_path, BODY * 3)
    received = b"".join([chunk async for chunk in waits.around(store).iter_object(KEY)])
    assert received == BODY * 3
    assert waits.taken == [1.0, 3.0]


async def test_a_long_upload_that_breaks_late_survives_a_short_outage(tmp_path):
    waits = Waits()
    path = tmp_path / "recording.mp4"
    path.write_bytes(BODY)

    class BreaksLate(Scripted):
        async def put_object(self, object_key, **kwargs):
            if not self.calls:
                waits.now += 200
            return await super().put_object(object_key, **kwargs)

    store = BreaksLate(*(_transient() for _ in range(3)))
    await waits.around(store).put_object(
        KEY, source_path=path, content_type="video/mp4"
    )
    assert waits.taken == [1.0, 3.0, 9.0]


async def test_a_download_that_gains_one_byte_and_hangs_is_given_up(tmp_path):
    waits = Waits()

    class Trickle(Scripted):
        async def iter_object(self, object_key):
            self.calls += 1
            yield self.content(object_key)[: self.calls]
            waits.now += 300  # the client's own read timeout
            raise _transient()

    store = Trickle()
    await _stored(store, tmp_path)
    with pytest.raises(RecordingSourceObjectStorageError):
        async for _ in waits.around(store).iter_object(KEY):
            pass
    assert store.calls == 2


async def test_reading_the_same_bytes_again_is_not_progress(tmp_path):
    waits = Waits()

    class Slow(Scripted):
        async def iter_object(self, object_key):
            async for chunk in super().iter_object(object_key):
                waits.now += 100
                yield chunk

    store = Slow(_transient(), _transient(), break_stream_at=(3, 2))
    await _stored(store, tmp_path, BODY * 3)
    with pytest.raises(RecordingSourceObjectStorageError):
        async for _ in waits.around(store).iter_object(KEY):
            pass
    assert waits.taken == [1.0]


async def test_the_waits_themselves_count():
    """Five tries of half a minute each leave no room for the last, long wait."""

    waits = Waits()

    class HalfAMinute(Scripted):
        async def head_object(self, object_key):
            waits.now += 30
            return await super().head_object(object_key)

    store = HalfAMinute(*(_transient() for _ in range(20)))
    with pytest.raises(RecordingSourceObjectStorageError):
        await waits.around(store).head_object(KEY)
    assert waits.taken == [1.0, 3.0, 9.0, 27.0]


async def test_no_wait_outlasts_the_claim():
    """Out of time while storage fails is still a storage failure."""

    waits = Waits()
    failures = [_transient() for _ in range(20)]
    store = Scripted(*failures)
    with repeating.storage_waits_end_at(waits.now + 10):
        with pytest.raises(RecordingSourceObjectStorageError) as raised:
            await waits.around(store).head_object(KEY)
    assert raised.value.outcome == "retryable"
    assert waits.taken == [1.0, 3.0]
    assert await waits.around(Scripted(_transient())).list_prefix("x") == ()
    assert waits.taken == [1.0, 3.0, 1.0]


async def test_a_claim_tells_storage_when_to_stop_waiting(monkeypatch):
    monkeypatch.setattr(settings, "recording_media_processing_timeout_seconds", 100)
    started = asyncio.get_running_loop().time() - 20
    async with worker._claim_deadline(started) as deadline:
        left = repeating._waits_end_at.get() - time.monotonic()
        assert left == pytest.approx(100 - 20 - 30, abs=1)
        assert deadline.when() == pytest.approx(started + 100)
    assert repeating._waits_end_at.get() is None


async def test_a_repeated_upload_sends_the_whole_file_again(tmp_path):
    waits, store = Waits(), Scripted(_transient())
    path = tmp_path / "segment.ts"
    path.write_bytes(BODY)
    stored = await waits.around(store).put_object(
        KEY, source_path=path, content_type="video/mp2t"
    )
    assert store.bodies == [BODY, BODY]
    assert stored.byte_count == len(BODY)
    assert store.content(KEY) == BODY


async def test_deletion_is_never_repeated(tmp_path):
    waits, store = Waits(), Scripted(_transient())
    await _stored(store, tmp_path)
    with pytest.raises(RecordingSourceObjectStorageError):
        await waits.around(store).delete_object(KEY)
    assert (store.calls, waits.taken) == (1, [])


@pytest.mark.parametrize("breaks", ((1, 1), (2, 1), (1, 3), (3, 4)))
async def test_a_broken_download_continues_without_a_lost_or_doubled_byte(
    tmp_path, breaks
):
    waits = Waits()
    store = Scripted(_transient(), _transient(), break_stream_at=breaks)
    await _stored(store, tmp_path)
    received = b"".join([chunk async for chunk in waits.around(store).iter_object(KEY)])
    assert received == BODY
    assert store.calls == 3


async def test_a_download_that_shrinks_between_tries_is_refused(tmp_path):
    waits = Waits()
    store = Scripted(_transient(), break_stream_at=(2,))
    await _stored(store, tmp_path)
    received = 0
    with pytest.raises(RecordingSourceObjectStorageError) as raised:
        async for chunk in waits.around(store).iter_object(KEY):
            received += len(chunk)
            if received > 1024 * 1024:
                store.overwrite(KEY, b"shorter")
    assert raised.value.outcome == "reconciliation_required"


async def test_the_log_names_the_fault_but_never_where(caplog):
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("synthetic", request=request)
        if attempts == 2:
            return httpx.Response(503)
        return httpx.Response(200, headers={"content-length": "7"})

    waits = Waits()
    with caplog.at_level(logging.WARNING, logger=repeating.__name__):
        head = await waits.around(_mock_client(handler)).head_object(KEY)
    assert head.size_bytes == 7
    details = [record.recording_storage for record in caplog.records]
    assert [(item["operation"], item["cause"]) for item in details] == [
        ("head", "ReadTimeout"),
        ("head", "store_response"),
    ]
    text = repr([record.__dict__ for record in caplog.records])
    for protected in (BUCKET, KEY, SECRET_ACCESS_KEY, "storage.example.test"):
        assert protected not in text


# -- the recording itself is read through the same patience ------------------


def _fails_once_then_serves() -> tuple[list[int], object]:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503)
        headers = {"content-length": str(len(SOURCE_BYTES))}
        if request.method == "HEAD":
            return httpx.Response(200, headers=headers)
        return httpx.Response(200, content=SOURCE_BYTES, headers=headers)

    return calls, handler


async def test_media_waits_for_the_recording_and_artifact_keeps_its_own_retry(
    monkeypatch, tmp_path
):
    _use_object_storage(monkeypatch)
    waits = Waits()
    calls, handler = _fails_once_then_serves()
    monkeypatch.setattr(
        artifact_worker,
        "RecordingSourceObjectStorageClient",
        lambda _settings: _mock_client(handler),
    )
    plain = artifact_worker.build_protected_source_fetcher(
        coordinates=_coordinates(), local_root=tmp_path
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await plain.materialize(_descriptor())
    assert raised.value.outcome == "retryable"

    calls.clear()
    patient = artifact_worker.build_protected_source_fetcher(
        coordinates=_coordinates(), local_root=tmp_path, wrap_client=waits.around
    )
    material = await patient.materialize(_descriptor())
    try:
        assert material.local_path.read_bytes() == SOURCE_BYTES
        assert waits.taken == [1.0]
    finally:
        await patient.release(material)


async def test_the_use_time_resolver_reads_the_recording_patiently(
    monkeypatch, tmp_path
):
    asked: list[object] = []

    def build(*, coordinates, local_root, wrap_client):
        asked.append(wrap_client)
        raise RecordingMediaSourceFailure("rejected", "stop_here")

    monkeypatch.setattr(media_resolver, "build_protected_source_fetcher", build)
    registration = SimpleNamespace(protected_coordinates=lambda: None)
    resolver = media_resolver.RecordingMediaSourceResolver(
        source_root=tmp_path, wrap_client=RetryingRecordingObjectStore
    )
    with pytest.raises(RecordingMediaSourceFailure):
        async with resolver.open(registration):
            raise AssertionError("never opened")
    assert asked == [RetryingRecordingObjectStore]


def test_the_worker_runs_with_patient_reads_and_writes(monkeypatch, tmp_path):
    _use_object_storage(monkeypatch)
    monkeypatch.setattr(settings, "recording_media_s3_bucket", "recording-media")
    monkeypatch.setattr(settings, "recording_media_work_root", str(tmp_path))
    monkeypatch.setattr(settings, "recording_media_expected_tool_version", "8")
    monkeypatch.setattr(
        settings, "recording_media_expected_tool_configuration_sha256", "a" * 64
    )
    runtime = worker._runtime()
    assert isinstance(runtime.storage._store, RetryingRecordingObjectStore)
    assert not isinstance(
        runtime.storage._plain_store, RetryingRecordingObjectStore
    )
    assert runtime.source_resolver._wrap_client is RetryingRecordingObjectStore


# -- the storage adapter ------------------------------------------------------


async def test_an_interrupted_final_check_leaves_no_files_behind(tmp_path):
    media_id, attempt_id = str(uuid4()), str(uuid4())
    family = f"recording-media/{media_id}/attempts/{attempt_id}/hls"

    class SecondMemberFails(InMemoryRecordingMediaObjectStore):
        async def iter_object(self, object_key):
            if object_key.endswith(".ts"):
                raise _transient()
            async for chunk in super().iter_object(object_key):
                yield chunk

    store = SecondMemberFails()
    for name in ("index.m3u8", "segment_00000.ts"):
        await _stored(store, tmp_path, b"member", f"{family}/{name}")
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    with pytest.raises(RecordingMediaStorageFailure) as raised:
        async with storage.open_protected_hls_family(
            media_id=media_id, attempt_id=attempt_id
        ):
            raise AssertionError("never opened")
    assert raised.value.outcome == "retryable"
    assert list((tmp_path / "work" / "recording_media_leases").iterdir()) == []


@pytest.mark.parametrize(
    ("failure", "answers"),
    [
        (_refused(), True),
        (RecordingSourceObjectStorageError("reconciliation_required", "odd"), True),
        (_transient(), False),
    ],
)
async def test_only_a_transient_failure_means_that_storage_is_silent(
    tmp_path, failure, answers
):
    waits, store = Waits(), Scripted(failure)
    storage = ProtectedRecordingMediaStorage(
        store=store, work_root=tmp_path, wrap_store=waits.around
    )
    assert await storage.answers() is answers
    # Asked once and without waiting: the worker asks again at its next poll.
    assert (store.calls, waits.taken) == (1, [])


# -- an attempt is never spent on a silent store -----------------------------


@pytest.fixture(autouse=True)
def _storage_was_available(monkeypatch):
    monkeypatch.setattr(worker, "_storage_silence", repeating.StorageSilence("media"))


@pytest.mark.parametrize("stage", ("processing", "validation"))
async def test_a_claim_is_undone_while_storage_is_silent(monkeypatch, caplog, stage):
    ids = _ids()

    class Repository:
        async def claim_next_media_work(self, *, conn):
            return _claimed_media(ids)

        async def claim_next_postprocessing(self, *, conn):
            return _claimed_postprocessing(ids, stage="validation")

    async def silent():
        return False

    pool = FakePool()
    process = (
        worker.process_next_media_work
        if stage == "processing"
        else worker.process_next_postprocessing
    )
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            decision = await process(
                repository=Repository(),
                authority=SimpleNamespace(),
                connection_pool=pool,
                runtime=SimpleNamespace(storage=SimpleNamespace(answers=silent)),
            )
            assert (decision.status, decision.reason_code) == (
                "idle",
                "recording_media_storage_unavailable",
            )
    assert [(c.commits, c.rollbacks) for c in pool.connections] == [(0, 1)] * 3
    assert [record.getMessage() for record in caplog.records] == [
        "RECORDING_STORAGE_UNAVAILABLE"
    ]


async def test_the_question_is_bounded_and_the_return_of_storage_is_logged(
    monkeypatch, caplog
):
    monkeypatch.setattr(repeating, "STORAGE_QUESTION_TIMEOUT_SECONDS", 0.01)

    async def hangs(_key):
        await asyncio.Event().wait()

    async def replies(_key):
        return None

    async def ask(head_object):
        answers = await repeating.store_answers(
            SimpleNamespace(head_object=head_object), "availability"
        )
        worker._storage_silence.observe(answers, now=0.0)
        return answers

    with caplog.at_level(logging.WARNING):
        assert not await asyncio.wait_for(ask(hangs), timeout=1)
        assert await ask(replies)
        assert await ask(replies)
    assert [record.getMessage() for record in caplog.records] == [
        "RECORDING_STORAGE_UNAVAILABLE",
        "RECORDING_STORAGE_AVAILABLE",
    ]


def test_lasting_silence_becomes_an_error_once_an_hour(caplog):
    """Nothing is claimed meanwhile, so nothing else would tell anyone."""

    silence = repeating.StorageSilence("media")
    with caplog.at_level(logging.WARNING):
        for second in range(0, 3 * 3600, 5):
            silence.observe(False, now=1000.0 + second)
        silence.observe(True, now=1000.0 + 3 * 3600)
    said = [
        (record.levelname, record.recording_storage["silent_seconds"])
        for record in caplog.records
    ]
    assert said == [
        ("WARNING", 0),
        ("ERROR", 600),
        ("ERROR", 4200),
        ("ERROR", 7800),
        ("WARNING", 10800),
    ]


def test_the_question_fits_inside_the_database_session_limit():
    limit = RUNTIME_DB_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS / 1000
    assert repeating.STORAGE_QUESTION_TIMEOUT_SECONDS <= limit / 1.5


# -- what counts as a known transient failure --------------------------------

TRANSIENT = RecordingMediaStorageFailure("retryable", "storage_fell")
TIMEOUT = tools.RecordingMediaToolFailure("media_tool_timeout")


@pytest.mark.parametrize(
    ("raised", "inside_lease", "expired", "expected"),
    [
        (TRANSIENT, None, False, ("storage_fell", "retryable")),
        (TRANSIENT, TRANSIENT, False, ("storage_fell", "retryable")),
        (
            RecordingMediaSourceFailure("retryable", "source_fell"),
            None,
            False,
            ("source_fell", "retryable"),
        ),
        (
            worker.RecordingMediaDeliveryFailure("retryable", "delivery_fell"),
            None,
            False,
            ("delivery_fell", "retryable"),
        ),
        # The lease's closing read fell, but the work had already ended.
        (
            TRANSIENT,
            TIMEOUT,
            False,
            ("media_tool_timeout", "reconciliation_required"),
        ),
        (
            TRANSIENT,
            worker.RecordingMediaHlsFailure("segment_mpegts_invalid"),
            False,
            ("segment_mpegts_invalid", "failed"),
        ),
        (
            TRANSIENT,
            asyncio.CancelledError(),
            False,
            ("recording_media_worker_processing_error", "reconciliation_required"),
        ),
        # An expired claim is unknown, whatever else was raised.
        (
            TRANSIENT,
            None,
            True,
            ("recording_media_claim_timeout", "reconciliation_required"),
        ),
        # Never transient on their own.
        (TIMEOUT, None, False, ("media_tool_timeout", "reconciliation_required")),
        (
            ConnectionError("database"),
            None,
            False,
            ("recording_media_worker_processing_error", "reconciliation_required"),
        ),
    ],
)
def test_only_the_storage_failure_that_ended_the_work_is_transient(
    raised, inside_lease, expired, expected
):
    work = worker._LeasedWork()
    if inside_lease is not None:
        with pytest.raises(type(inside_lease)):
            with work:
                raise inside_lease
    deadline = SimpleNamespace(expired=lambda: expired)
    assert worker._claim_failure(raised, deadline=deadline, work=work) == expected


def test_work_that_finished_is_not_blamed_for_the_lease():
    work = worker._LeasedWork()
    with pytest.raises(RuntimeError):
        with work:
            raise RuntimeError("first lease")
    with work:
        pass
    assert work.failure is None


@pytest.mark.parametrize(
    ("stage", "row", "seconds"),
    [
        ("ingest", {"attempt_number": 1, "max_attempts": 5}, 600),
        ("processing", {"attempt_number": 2, "max_attempts": 5}, 3600),
        ("processing", {"attempt_number": 3, "max_attempts": 5}, None),
        # An attempt that a person started is not followed by the worker's own.
        ("processing", {"attempt_number": 4, "max_attempts": 5}, None),
        ("processing", {"attempt_number": 1, "max_attempts": 1}, None),
        ("validation", {"attempts": 1, "max_attempts": 4}, 600),
        ("validation", {"attempts": 2, "max_attempts": 4}, 3600),
        ("validation", {"attempts": 3, "max_attempts": 4}, None),
        ("delivery", {"attempts": 2, "max_attempts": 4}, 600),
        ("delivery", {"attempts": 3, "max_attempts": 4}, 3600),
        ("delivery", {"attempts": 4, "max_attempts": 4}, None),
        # Lessons taken in before this act have three of each, and the last
        # processing attempt is a person's there too.
        ("processing", {"attempt_number": 1, "max_attempts": 3}, 600),
        ("processing", {"attempt_number": 2, "max_attempts": 3}, None),
        ("processing", {"attempt_number": 3, "max_attempts": 3}, None),
        ("validation", {"attempts": 1, "max_attempts": 3}, 600),
        ("validation", {"attempts": 2, "max_attempts": 3}, None),
        ("delivery", {"attempts": 2, "max_attempts": 3}, 600),
        ("delivery", {"attempts": 3, "max_attempts": 3}, None),
    ],
)
def test_waits_grow_and_end_at_the_third_failure(stage, row, seconds):
    due = worker._transient_retry_at({**row, "work_stage": stage}, failure_stage=stage)
    if seconds is None:
        assert due is None
    else:
        assert (due - datetime.now(UTC)).total_seconds() == pytest.approx(
            seconds, abs=5
        )


def test_a_longer_first_wait_does_not_push_the_second_past_an_hour(monkeypatch):
    monkeypatch.setattr(settings, "recording_media_transient_retry_seconds", 900)
    due = worker._transient_retry_at(
        {"attempt_number": 2, "max_attempts": 5}, failure_stage="processing"
    )
    assert (due - datetime.now(UTC)).total_seconds() == pytest.approx(3600, abs=5)


def test_the_worker_leaves_attempts_for_a_person(monkeypatch):
    _local_environment(monkeypatch)
    lifetime = Settings(_env_file=None).recording_media_max_attempts
    assert lifetime - worker.AUTOMATIC_TRIES == 2


async def test_a_retry_is_visible_in_the_log_and_the_metrics(caplog):
    ids = _ids()
    asked: list[dict] = []

    class Authority:
        async def retry_after_transient_failure(self, **kwargs):
            asked.append(kwargs)

    before = worker.get_metrics()
    with caplog.at_level(logging.WARNING, logger=worker.__name__):
        decision = await worker._record_terminal_problem(
            row={**_claimed_media(ids), "max_attempts": 3},
            reason_code="storage_fell",
            outcome="retryable",
            failure_stage="processing",
            attempt_closed=False,
            repository=object(),
            authority=Authority(),
            connection_pool=FakePool(),
        )
    assert decision.status == "retry_scheduled"
    assert asked[0]["validation_claim_token"] is None
    (record,) = caplog.records
    assert record.getMessage() == "CANONICAL_RECORDING_MEDIA_RETRY_SCHEDULED"
    assert record.recording_media_worker["reason_code"] == "storage_fell"
    assert ids["media"] not in repr(record.__dict__)
    after = worker.get_metrics()
    assert {key for key in after if after[key] != before.get(key)}


@pytest.mark.parametrize("outcome", ("retryable", "failed", "reconciliation_required"))
async def test_a_lesson_that_stops_is_reported_as_an_error(caplog, outcome):
    ids = _ids()

    class Authority:
        async def record_deterministic_failure(self, **_):
            return SimpleNamespace(disposition="failed")

        async def require_reconciliation(self, **_):
            return SimpleNamespace(disposition="reconciliation_required")

    with caplog.at_level(logging.WARNING, logger=worker.__name__):
        decision = await worker._record_terminal_problem(
            row={**_claimed_media(ids), "attempt_number": 3, "max_attempts": 5},
            reason_code="storage_fell",
            outcome=outcome,
            failure_stage="processing",
            attempt_closed=False,
            repository=object(),
            authority=Authority(),
            connection_pool=FakePool(),
        )
    assert decision.status == (
        "failed" if outcome == "failed" else "reconciliation_required"
    )
    (record,) = caplog.records
    assert (record.levelname, record.getMessage()) == (
        "ERROR",
        "CANONICAL_RECORDING_MEDIA_LESSON_STOPPED",
    )
    detail = record.recording_media_worker
    assert detail["reason_code"] == "storage_fell"
    assert detail["correlation"] == worker._correlation(ids["media"], ids["attempt"])
    assert ids["media"] not in repr(record.__dict__)


async def test_an_outcome_that_could_not_be_written_is_not_called_a_stop(caplog):
    """Recovery finds what is left of it, and reports what becomes of the lesson."""

    class Authority:
        async def require_reconciliation(self, **_):
            raise ConnectionError("synthetic")

    with caplog.at_level(logging.WARNING, logger=worker.__name__):
        decision = await worker._record_terminal_problem(
            row={**_claimed_media(_ids()), "max_attempts": 5},
            reason_code="media_tool_timeout",
            outcome="reconciliation_required",
            failure_stage="processing",
            attempt_closed=False,
            repository=object(),
            authority=Authority(),
            connection_pool=FakePool(),
        )
    assert decision.status == "stale"
    assert [(record.levelname, record.getMessage()) for record in caplog.records] == [
        ("WARNING", "CANONICAL_RECORDING_MEDIA_OUTCOME_NOT_RECORDED")
    ]


async def test_the_authority_refuses_a_retry_without_exactly_one_claim():
    for tokens in (
        {"claim_token": None, "validation_claim_token": None},
        {"claim_token": "a", "validation_claim_token": "b"},
    ):
        with pytest.raises(worker.media_authority.RecordingMediaConflict):
            await worker.media_authority.retry_after_transient_failure(
                media_id=str(uuid4()),
                attempt_id=str(uuid4()),
                failure_stage="processing",
                reason_code="storage_fell",
                evidence_fingerprint="a" * 64,
                next_attempt_at=datetime.now(UTC),
                repository=SimpleNamespace(),
                conn=object(),
                **tokens,
            )


# -- a two-hour lesson --------------------------------------------------------

TWO_HOURS = 2 * 60 * 60
MEDIAN, SLOWEST = 17.5, 28.7


def test_every_limit_holds_a_two_hour_lesson(monkeypatch):
    _local_environment(monkeypatch)
    limits = Settings(_env_file=None)
    minutes = TWO_HOURS / 60
    assert limits.recording_media_processing_timeout_seconds == 3600
    assert minutes * MEDIAN < minutes * SLOWEST < 3600
    # A lesson in its last second is not abandoned: the lease still has to
    # close and the outcome to be written.
    assert limits.recording_media_stale_lock_seconds - 3600 >= 600
    # The frame probe may take a tenth of the lesson, up to fifteen minutes.
    assert tools._frame_probe_timeout_seconds(TWO_HOURS) == 720
    # The step before Media decodes the recording once.  A frame probe is the
    # slower of the two passes and has never needed more than its tenth.
    assert limits.recording_artifact_validation_timeout_seconds >= TWO_HOURS * 0.10
    # A six-second segment each, in one playlist.
    segments = TWO_HOURS / limits.recording_media_hls_segment_seconds
    assert segments < hls._MAX_FAMILY_MEMBERS / 5
    assert segments * 60 < hls._MAX_PLAYLIST_BYTES / 5
    # A segment link must outlive the replay it was issued for.
    assert hls_playback_tokens.REPLAY_MEMBER_TOKEN_TTL_SECONDS > TWO_HOURS


@pytest.mark.parametrize("value", (0, -1))
def test_the_first_wait_must_be_a_real_wait(monkeypatch, tmp_path, value):
    _local_environment(monkeypatch)
    with pytest.raises(ValueError, match="requires positive worker, retry"):
        Settings(
            _env_file=None,
            **{
                **_enabled(tmp_path),
                "recording_media_transient_retry_seconds": value,
            },
        )
