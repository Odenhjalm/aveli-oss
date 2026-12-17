"""A recorded lesson must survive a storage fault, and never be tried for ever.

The worker, the authority, the repository and the storage adapter are the real
ones, on a real PostgreSQL database with every locked slot applied.  Only the
object store behind the adapter and the media tools are stand-ins, because the
store has to fail on command.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import hashlib
import logging
from pathlib import Path
import shutil
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.repositories import gathering_recording_media as repository
from app.services import gathering_recording_media_service as authority
from app.services import gathering_recording_media_worker as worker
from app.services import recording_media_hls as hls
from app.services import recording_object_store_retry as repeating
from app.services import recording_media_tool_runner as tools
from app.services.gathering_recording_media_source_resolver import (
    RecordingMediaSourceFailure,
)
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
)
from app.services.recording_object_store_retry import (
    RetryingRecordingObjectStore,
)
from app.services.recording_source_object_storage import (
    RecordingSourceObjectStorageError,
)
from tests import test_canonical_recording_media_real_schema_rp4i as rp4
from tests._recording_media_object_store_support import (
    InMemoryRecordingMediaObjectStore,
)
from tests._scratch_database import drop_scratch_database
from tests.test_canonical_recording_artifact_real_schema_rp3i import (
    _seed_product_home,
    _seed_recording_lineage,
)
from tests.test_canonical_recording_media_postprocessing_fencing_db import (
    _isolated_locked_database,
)
from tests.test_recording_media_frame_threads import _command, _pin


pytestmark = pytest.mark.anyio("asyncio")

STORE_REASON = "artifact_source_object_storage_temporarily_unavailable"
WRITE_FAILED = f"recording_media_storage_write_failed__{STORE_REASON}"
READ_FAILED = f"recording_media_storage_object_unavailable__{STORE_REASON}"
SOURCE_FAILED = "recording_media_source_object_storage_temporarily_unavailable"

SESSION_LIMITS = " ".join(
    f"-c {name}=15000"
    for name in (
        "statement_timeout",
        "lock_timeout",
        "idle_in_transaction_session_timeout",
    )
)


class FaultyStore(InMemoryRecordingMediaObjectStore):
    """An object store that is down whenever the test says so."""

    def __init__(self) -> None:
        super().__init__()
        self.down = lambda operation, key: False
        self.failures = 0
        self.without_claim_end: set[str] = set()

    def _answer(self, operation: str, key: str) -> None:
        if repeating._waits_end_at.get() is None:
            self.without_claim_end.add(key)
        if self.down(operation, key):
            self.failures += 1
            raise RecordingSourceObjectStorageError(
                "retryable", "artifact_source_object_storage_temporarily_unavailable"
            )

    async def put_object(self, object_key, *, source_path, content_type):
        self._answer("put", object_key)
        return await super().put_object(
            object_key, source_path=source_path, content_type=content_type
        )

    async def iter_object(self, object_key):
        self._answer("get", object_key)
        async for chunk in super().iter_object(object_key):
            yield chunk

    async def head_object(self, object_key):
        self._answer("head", object_key)
        return await super().head_object(object_key)

    async def list_prefix(self, prefix):
        self._answer("list", prefix)
        return await super().list_prefix(prefix)


def _pool(conninfo: str) -> AsyncConnectionPool:
    """The production pool's contract, on the scratch database."""

    return AsyncConnectionPool(
        conninfo,
        min_size=1,
        max_size=4,
        kwargs={"row_factory": dict_row, "options": SESSION_LIMITS},
        open=False,
    )


def _probe(container: str) -> hls.MediaProbe:
    return hls.MediaProbe(
        60.0,
        (hls.VideoStreamProbe("h264", "yuv420p", 0.0),),
        container_names=(container,),
    )


class Runner:
    ffmpeg_executable = "/pinned/ffmpeg"

    async def verify_toolchain(self):
        return tools.VerifiedMediaToolchain("v1", "v1", "1" * 64, "1" * 64)

    async def probe(self, path, *, include_timestamp_evidence=False):
        return _probe("mov")


def _validated(family: hls.HlsAttemptFamily) -> hls.ValidatedHlsFamily:
    inspection = hls.inspect_hls_vod_family(family.root)
    return hls.ValidatedHlsFamily(
        family=family,
        inspection=inspection,
        source_duration_seconds=60.0,
        output_duration_seconds=60.0,
        members=hls.measure_family_integrity(family.root, inspection),
        output_probe=_probe("hls"),
        duration_coherent=True,
        timeline_coherent=True,
    )


async def _remux(*, workspace_root, media_identity, attempt_identity, **_):
    family = hls.prepare_attempt_family(
        workspace_root,
        media_identity=media_identity,
        attempt_identity=attempt_identity,
    )
    family.entry_playlist.write_text(
        "#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:60\n"
        "#EXT-X-MEDIA-SEQUENCE:0\n#EXT-X-PLAYLIST-TYPE:VOD\n"
        "#EXT-X-INDEPENDENT-SEGMENTS\n#EXTINF:60.000000,\n"
        "segment_00000.ts\n#EXT-X-ENDLIST\n",
        encoding="utf-8",
    )
    (family.root / "segment_00000.ts").write_bytes(b"\x47" + bytes(187))
    return hls.RecordingMediaHlsAttemptResult("copy_remux", _validated(family))


async def _validate(*, family, **_):
    return _validated(family)


@pytest.fixture(scope="module")
def template_database():
    with _isolated_locked_database() as conninfo:
        yield psycopg.conninfo.conninfo_to_dict(conninfo)


@pytest.fixture
def database(template_database):
    name = f"aveli_transient_retry_{uuid4().hex[:12]}"
    admin, conninfo = rp4._database_urls(name)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {} STRATEGY = 'file_copy'").format(
                sql.Identifier(name), sql.Identifier(template_database["dbname"])
            )
        )
        # These databases live for a second; no commit has to reach the disk.
        conn.execute(
            sql.SQL("ALTER DATABASE {} SET synchronous_commit = off").format(
                sql.Identifier(name)
            )
        )
    try:
        yield conninfo
    finally:
        drop_scratch_database(admin, name)


class Lesson:
    """One recorded lesson, promoted and ready for the Media worker."""

    def __init__(self, pool, tmp_path, store, source, tool_runner) -> None:
        self.pool = pool
        self.store = store
        self.source = source
        self.work_root = tmp_path / "work"
        self.waits: list[float] = []
        self.source_is_down = False
        self.source_closes_badly = False

        @asynccontextmanager
        async def open_source(registration):
            assert registration.accepted_source_byte_count == source.stat().st_size
            if self.source_is_down:
                raise RecordingMediaSourceFailure("retryable", SOURCE_FAILED)
            try:
                yield SimpleNamespace(local_path=source)
            finally:
                if self.source_closes_badly:
                    raise RecordingMediaSourceFailure("retryable", SOURCE_FAILED)

        async def no_wait(_seconds):
            return None

        self.runtime = worker.RecordingMediaRuntime(
            source_resolver=SimpleNamespace(open=open_source),
            storage=ProtectedRecordingMediaStorage(
                store=store,
                work_root=self.work_root,
                wrap_store=lambda plain: RetryingRecordingObjectStore(
                    plain, sleep=no_wait
                ),
            ),
            tool_runner=tool_runner,
            work_root=self.work_root,
        )

    async def run(self) -> worker.RecordingMediaWorkerRun:
        return await worker.run_once(
            repository=repository,
            authority=authority,
            connection_pool=self.pool,
            runtime=self.runtime,
        )

    async def process(self) -> None:
        """Everything up to the final check, and nothing of it."""

        await worker.process_next_intake(
            repository=repository, authority=authority, connection_pool=self.pool
        )
        await worker.process_next_media_work(
            repository=repository,
            authority=authority,
            connection_pool=self.pool,
            runtime=self.runtime,
        )

    async def rows(self, query: str) -> list[dict]:
        async with self.pool.connection() as conn:
            return await (await conn.execute(query)).fetchall()

    async def attempts(self) -> list[dict]:
        return await self.rows(
            "select id::text, attempt_number, attempt_state, next_attempt_at,"
            " last_reason_code, max_attempts"
            " from app.gathering_recording_media_processing_attempts"
            " order by attempt_number"
        )

    async def final_check(self) -> dict:
        (row,) = await self.rows(
            "select work_stage, work_state, attempts, max_attempts, next_attempt_at,"
            " claim_token, last_reason_code"
            " from app.gathering_recording_media_postprocessing_obligations"
            " order by created_at desc limit 1"
        )
        return row

    async def events(self) -> list[tuple[str, str]]:
        return [
            (row["event_type"], row["reason_code"])
            for row in await self.rows(
                "select event_type, reason_code from"
                " app.gathering_recording_media_events order by event_sequence"
            )
        ]

    async def state(self) -> str:
        """The one Media this lesson may ever have."""

        (row,) = await self.rows(
            "select state::text as state from app.media_assets"
            " where purpose::text='classroom_recording_artifact'"
        )
        return row["state"]

    async def let_the_wait_pass(self) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "update app.gathering_recording_media_processing_attempts"
                " set next_attempt_at=now() - interval '1 second',"
                " authority_version=authority_version+1"
                " where attempt_state='pending'"
            )

    async def abandon(self, release) -> list[dict]:
        """Take the open claim back, as recovery does when a worker is gone."""

        async with self.pool.connection() as conn:
            now = (await (await conn.execute("select now() as at")).fetchone())["at"]
            waits = {"next_attempt_at": now} if "postproc" in release.__name__ else {}
            return await release(stale_before=now, limit=5, conn=conn, **waits)

    async def restart_by_hand(self, attempt_id: str) -> None:
        """The two authority steps every recovery tool takes."""

        (row,) = await self.rows("select id::text from app.media_assets")
        shared = {
            "media_id": row["id"],
            "evidence_fingerprint": "b" * 64,
            "repository": repository,
        }
        async with self.pool.connection() as conn:
            await authority.resolve_reconciliation(
                attempt_id=attempt_id,
                reason_code="storage_repaired",
                conn=conn,
                **shared,
            )
            await authority.schedule_retry(
                previous_attempt_id=attempt_id,
                earliest_proven_safe_state="ingesting",
                prior_attempt_quiescent=True,
                conn=conn,
                **shared,
            )

    def leftovers(self) -> list[Path]:
        return [path for path in self.work_root.rglob("*") if path.is_file()]


async def _promote(conninfo, monkeypatch, *, source: Path, duration_ms=60_000):
    accepted = rp4._accepted_validation

    def evidence(seed):
        return {
            **accepted(seed),
            "byte_count": source.stat().st_size,
            "checksum_digest": hashlib.sha256(source.read_bytes()).hexdigest(),
            "container_duration_ms": duration_ms,
            "primary_video_duration_ms": duration_ms,
        }

    monkeypatch.setattr(rp4, "_accepted_validation", evidence)
    with psycopg.connect(conninfo, autocommit=True, row_factory=dict_row) as seed:
        teacher_id, classroom_id = _seed_product_home(seed)
        lineage = _seed_recording_lineage(
            seed, teacher_id=teacher_id, classroom_id=classroom_id
        )
    async with await psycopg.AsyncConnection.connect(
        conninfo, row_factory=dict_row
    ) as conn:
        await rp4._promote_artifact(conn, handoff_id=lineage.handoff_id)


@pytest.fixture
async def lesson(database, tmp_path, monkeypatch):
    source = tmp_path / "recording.mp4"
    source.write_bytes(b"synthetic original recording " * 4096)
    await _promote(database, monkeypatch, source=source)
    monkeypatch.setattr(worker, "process_recording_media_hls_attempt", _remux)
    monkeypatch.setattr(worker, "validate_hls_vod_family", _validate)
    monkeypatch.setattr(worker, "_storage_silence", repeating.StorageSilence("media"))
    async with _pool(database) as pool:
        yield Lesson(pool, tmp_path, FaultyStore(), source, Runner())


def _pass_waits_at_once(lesson: Lesson, monkeypatch) -> None:
    """Keep the worker's own choice of wait on record, but let it pass at once."""

    choose = worker._transient_retry_at

    def already_passed(row, *, failure_stage):
        due = choose(row, failure_stage=failure_stage)
        if due is None:
            return None
        lesson.waits.append(round((due - datetime.now(UTC)).total_seconds(), -1))
        return datetime.now(UTC)

    monkeypatch.setattr(worker, "_transient_retry_at", already_passed)


async def test_a_healthy_lesson_still_needs_one_attempt(lesson):
    await lesson.run()
    assert await lesson.state() == "ready", await lesson.events()
    assert [row["attempt_state"] for row in await lesson.attempts()] == ["succeeded"]
    assert (await lesson.final_check())["attempts"] == 2
    assert lesson.store.failures == 0
    # Processing and final check both tell storage when their claim ends.  Only
    # the question before a claim is asked outside one.
    assert lesson.store.without_claim_end == {"recording-media/availability"}


async def test_a_dropped_connection_is_waited_out_inside_the_attempt(lesson):
    seen: dict[tuple[str, str], int] = {}

    def first_two_calls(operation, key):
        if key.endswith("/availability"):
            return False
        seen[operation, key] = seen.get((operation, key), 0) + 1
        return seen[operation, key] <= 2

    lesson.store.down = first_two_calls
    await lesson.run()
    assert lesson.store.failures > 10
    assert await lesson.state() == "ready"
    assert len(await lesson.attempts()) == 1


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("reading the recording", SOURCE_FAILED),
        ("storing the recording", WRITE_FAILED),
        ("storing the video", WRITE_FAILED),
        ("reading the video back", READ_FAILED),
    ],
    ids=lambda value: value.replace(" ", "_"),
)
async def test_a_storage_fault_gets_a_new_attempt_that_finishes_the_lesson(
    lesson, fault, reason
):
    lesson.source_is_down = fault == "reading the recording"
    lesson.store.down = {
        "reading the recording": lambda operation, key: False,
        "storing the recording": (
            lambda operation, key: operation == "put" and "/source/" in key
        ),
        "storing the video": (
            lambda operation, key: operation == "put" and "/hls/" in key
        ),
        "reading the video back": (
            lambda operation, key: operation == "get" and "/hls/" in key
        ),
    }[fault]
    before = datetime.now(UTC)
    await lesson.run()

    first, second = await lesson.attempts()
    assert (first["attempt_state"], first["last_reason_code"]) == ("failed", reason)
    assert second["attempt_state"] == "pending"
    assert 590 <= (second["next_attempt_at"] - before).total_seconds() <= 660
    assert await lesson.state() == "ingesting"
    assert (await lesson.events())[-2:] == [
        ("attempt_failed", reason),
        ("retry_scheduled", "media_retry_scheduled"),
    ]
    assert lesson.leftovers() == []

    # Storage is back, but ten minutes have not passed.
    lesson.source_is_down = False
    lesson.store.down = lambda operation, key: False
    await lesson.run()
    assert (await lesson.attempts())[1]["attempt_state"] == "pending"

    await lesson.let_the_wait_pass()
    await lesson.run()
    assert await lesson.state() == "ready"
    first, second = await lesson.attempts()
    assert [first["attempt_state"], second["attempt_state"]] == ["failed", "succeeded"]
    originals = [key for key in lesson.store.keys() if key.endswith("/source/original")]
    assert len(originals) == 1
    assert lesson.store.content(originals[0]) == lesson.source.read_bytes()
    family = [key for key in lesson.store.keys() if second["id"] in key]
    assert len(family) == 2
    assert lesson.leftovers() == []


async def test_three_storage_faults_park_the_lesson_without_a_fourth(
    lesson, monkeypatch
):
    _pass_waits_at_once(lesson, monkeypatch)
    lesson.store.down = lambda operation, key: operation == "put" and "/hls/" in key
    for _ in range(4):
        await lesson.run()
    attempts = await lesson.attempts()
    assert [row["attempt_state"] for row in attempts] == [
        "failed",
        "failed",
        "reconciliation_required",
    ]
    assert {row["last_reason_code"] for row in attempts} == {WRITE_FAILED}
    assert lesson.waits == [600, 3600]
    assert await lesson.state() == "reconciliation_required"
    assert lesson.leftovers() == []

    # The limit cannot be raised afterwards, so two attempts were kept back.  A
    # person can still start the lesson again when the fault is repaired.
    assert {row["max_attempts"] for row in attempts} == {5}
    lesson.store.down = lambda operation, key: False
    await lesson.restart_by_hand(attempts[-1]["id"])
    await lesson.run()
    assert await lesson.state() == "ready"
    assert len(await lesson.attempts()) == 4


async def test_an_attempt_started_by_a_person_is_not_repeated_by_the_worker(
    lesson, monkeypatch
):
    _pass_waits_at_once(lesson, monkeypatch)
    lesson.store.down = lambda operation, key: operation == "put" and "/hls/" in key
    for _ in range(2):
        await lesson.run()
    await lesson.restart_by_hand((await lesson.attempts())[-1]["id"])
    for _ in range(3):
        await lesson.run()
    attempts = await lesson.attempts()
    assert len(attempts) == 4
    assert attempts[-1]["attempt_state"] == "reconciliation_required"
    assert lesson.waits == [600, 3600]


STEP = {
    "validation": "validate_hls_vod_family",
    "delivery": "_prove_delivery_readiness",
}


async def test_a_lesson_with_the_old_limit_keeps_its_last_attempt(lesson, monkeypatch):
    """Lessons already parked have three attempts; the third is a person's."""

    monkeypatch.setattr(worker.settings, "recording_media_max_attempts", 3)
    _pass_waits_at_once(lesson, monkeypatch)
    lesson.store.down = lambda operation, key: operation == "put" and "/hls/" in key
    for _ in range(3):
        await lesson.run()
    attempts = await lesson.attempts()
    assert [row["attempt_state"] for row in attempts] == [
        "failed",
        "reconciliation_required",
    ]
    lesson.store.down = lambda operation, key: False
    await lesson.restart_by_hand(attempts[-1]["id"])
    await lesson.run()
    assert await lesson.state() == "ready"


@pytest.mark.parametrize(
    ("first_fault", "attempts", "checks"),
    [("put", ["failed", "succeeded"], 2), ("list", ["succeeded"], 3)],
    ids=("processing", "final_check"),
)
async def test_an_outage_spends_only_the_try_it_interrupted(
    lesson, monkeypatch, first_fault, attempts, checks
):
    """However long it lasts, and even though every wait has already passed."""

    _pass_waits_at_once(lesson, monkeypatch)
    outage = True

    def down(operation, key):
        starts = operation == first_fault and "/hls" in key
        return outage and (starts or lesson.store.failures > 0)

    lesson.store.down = down
    await lesson.run()
    interrupted = (await lesson.attempts(), await lesson.events())
    for _ in range(25):
        await lesson.run()
    assert (await lesson.attempts(), await lesson.events()) == interrupted
    assert lesson.waits == [600]

    outage = False
    await lesson.run()
    assert await lesson.state() == "ready"
    assert [row["attempt_state"] for row in await lesson.attempts()] == attempts
    assert (await lesson.final_check())["attempts"] == checks


async def test_the_final_check_waits_its_turn(lesson, monkeypatch):
    async def interrupted(**_):
        raise worker.RecordingMediaStorageFailure("retryable", READ_FAILED)

    monkeypatch.setattr(worker, STEP["validation"], interrupted)
    before = datetime.now(UTC)
    await lesson.run()
    waiting = await lesson.final_check()
    assert (waiting["work_state"], waiting["last_reason_code"]) == (
        "pending",
        READ_FAILED,
    )
    assert 590 <= (waiting["next_attempt_at"] - before).total_seconds() <= 660
    assert await lesson.state() == "validating"
    monkeypatch.setattr(worker, STEP["validation"], _validate)
    await lesson.run()
    assert (await lesson.final_check())["attempts"] == 1


@pytest.mark.parametrize("stage", ("validation", "delivery"))
async def test_the_final_check_is_repeated_without_new_processing(
    lesson, monkeypatch, stage
):
    _pass_waits_at_once(lesson, monkeypatch)
    real = getattr(worker, STEP[stage])
    remaining = 2

    async def interrupted(**kwargs):
        nonlocal remaining
        if remaining:
            remaining -= 1
            raise worker.RecordingMediaStorageFailure("retryable", READ_FAILED)
        return await real(**kwargs)

    monkeypatch.setattr(worker, STEP[stage], interrupted)
    for _ in range(3):
        await lesson.run()

    assert remaining == 0
    assert await lesson.state() == "ready"
    assert lesson.waits == [600, 3600]
    assert [row["attempt_state"] for row in await lesson.attempts()] == ["succeeded"]
    assert (await lesson.final_check())["attempts"] == 4
    retries = [
        event for event in await lesson.events() if event[0] == "retry_scheduled"
    ]
    assert retries == [("retry_scheduled", READ_FAILED)] * 2


@pytest.mark.parametrize("stage", ("validation", "delivery"))
async def test_three_faults_in_the_final_check_park_the_lesson(
    lesson, monkeypatch, stage
):
    _pass_waits_at_once(lesson, monkeypatch)

    async def interrupted(**_):
        raise worker.RecordingMediaStorageFailure("retryable", READ_FAILED)

    monkeypatch.setattr(worker, STEP[stage], interrupted)
    for _ in range(5):
        await lesson.run()
    assert await lesson.state() == "reconciliation_required"
    parked = await lesson.final_check()
    assert (parked["work_stage"], parked["work_state"]) == (
        stage,
        "reconciliation_required",
    )
    assert parked["attempts"] == (3 if stage == "validation" else 4)
    assert lesson.waits == [600, 3600]
    assert len(await lesson.attempts()) == 1


async def test_a_check_recovered_twice_after_restarts_still_reaches_delivery(lesson):
    """With one limit for both stages, the third claim left delivery unclaimable."""

    await lesson.process()
    for _ in range(2):
        async with lesson.pool.connection() as conn:
            assert await repository.claim_next_postprocessing(conn=conn)
        released = await lesson.abandon(repository.release_stale_postprocessing)
        assert [row["work_state"] for row in released] == ["pending"]
    await lesson.run()
    assert await lesson.state() == "ready"


@pytest.mark.parametrize(("stage", "restarts"), [("processing", 1), ("validation", 3)])
async def test_only_a_restart_that_parks_the_lesson_is_reported(
    lesson, monkeypatch, caplog, stage, restarts
):
    """A vanished worker cannot report itself; the one that finds the claim does."""

    claim = repository.claim_next_media_work
    if stage == "processing":
        await worker.process_next_intake(
            repository=repository, authority=authority, connection_pool=lesson.pool
        )
    else:
        claim = repository.claim_next_postprocessing
        await lesson.process()
    monkeypatch.setattr(worker.settings, "recording_media_stale_lock_seconds", 1)
    monkeypatch.setattr(worker.settings, "recording_media_retry_seconds", 1)
    reports = []
    for _ in range(restarts):
        async with lesson.pool.connection() as conn:
            claimed = await claim(conn=conn)
        await asyncio.sleep(1.1)
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger=worker.__name__):
            await worker._recover_stale(
                repository=repository, connection_pool=lesson.pool, batch_size=2
            )
        reports.append([record.recording_media_worker for record in caplog.records])
        await asyncio.sleep(1.1)
    assert await lesson.state() == "reconciliation_required"
    assert reports[:-1] == [[]] * (restarts - 1)
    (report,) = reports[-1]
    assert (report["failure_stage"], report["status"]) == (
        stage,
        "reconciliation_required",
    )
    assert report["correlation"] == worker._correlation(
        claimed["media_asset_id"], claimed["processing_attempt_id"]
    )


async def test_the_last_stale_claim_parks_the_check_for_good(lesson):
    await lesson.process()
    outcomes = []
    for _ in range(3):
        async with lesson.pool.connection() as conn:
            assert await repository.claim_next_postprocessing(conn=conn)
        (released,) = await lesson.abandon(repository.release_stale_postprocessing)
        outcomes.append(released["work_state"])
    assert outcomes == ["pending", "pending", "reconciliation_required"]
    assert await lesson.state() == "reconciliation_required"
    # One claim remains on the counter, but it belongs to a delivery that a
    # fourth validation would leave stranded.
    async with lesson.pool.connection() as conn:
        assert not await repository.retry_postprocessing(
            postprocessing_obligation_id=released["postprocessing_obligation_id"],
            evidence_fingerprint="a" * 64,
            next_attempt_at=None,
            conn=conn,
        )


async def test_the_database_side_also_keeps_the_last_claim_for_delivery(lesson):
    """The worker asks first; the repository refuses even if it did not."""

    await lesson.process()
    for allowed in (True, True, False):
        async with lesson.pool.connection() as conn:
            claim = await repository.claim_next_postprocessing(conn=conn)
            scheduled = await repository.schedule_postprocessing_retry(
                processing_attempt_id=claim["processing_attempt_id"],
                validation_claim_token=claim["validation_claim_token"],
                expected_stage="validation",
                reason_code=READ_FAILED,
                evidence_fingerprint="a" * 64,
                next_attempt_at=datetime.now(UTC),
                conn=conn,
            )
            assert (scheduled is not None) is allowed


@pytest.mark.parametrize(
    ("failure", "state"),
    [
        (worker.RecordingMediaStorageFailure("failed", "storage_gone"), "failed"),
        (
            worker.RecordingMediaToolFailure("media_tool_timeout"),
            "reconciliation_required",
        ),
    ],
    ids=("permanent", "unknown"),
)
async def test_permanent_and_unknown_failures_are_not_retried(
    lesson, monkeypatch, failure, state
):
    async def broken(**_):
        raise failure

    monkeypatch.setattr(worker, "process_recording_media_hls_attempt", broken)
    await lesson.run()
    await lesson.run()
    assert await lesson.state() == state
    assert [row["attempt_state"] for row in await lesson.attempts()] == [state]


@pytest.mark.parametrize(
    "lease", ("recording", "stored copy", "copy in the final check", "video")
)
async def test_a_tool_failure_is_not_renamed_by_a_lease_that_closes_badly(
    lesson, monkeypatch, lease
):
    """A tool that may still be running must never be started over."""

    stuck = worker.RecordingMediaToolFailure("media_tool_abort_unconfirmed")

    async def stuck_tool(*_, **__):
        lesson.source_closes_badly = True
        lesson.store.down = lambda operation, key: operation == "get"
        raise stuck

    if lease == "copy in the final check":
        await lesson.process()
    if lease in {"recording", "copy in the final check"}:
        monkeypatch.setattr(lesson.runtime.tool_runner, "probe", stuck_tool)
    else:
        step = "process_recording_media_hls_attempt"
        monkeypatch.setattr(
            worker, STEP["validation"] if lease == "video" else step, stuck_tool
        )
    await lesson.run()
    assert lesson.source_closes_badly
    assert await lesson.state() == "reconciliation_required"
    reason = (await lesson.events())[-1]
    assert reason == ("reconciliation_required", "media_tool_abort_unconfirmed")


async def test_a_retry_that_cannot_be_recorded_leaves_nothing_half_done(
    lesson, monkeypatch
):
    async def refused(**_):
        raise psycopg.OperationalError("synthetic")

    monkeypatch.setattr(worker, "DATABASE_WAITS_SECONDS", (0.0, 0.0))
    monkeypatch.setattr(repository, "schedule_media_retry", refused)
    lesson.store.down = lambda operation, key: operation == "put" and "/hls/" in key
    await lesson.run()
    (attempt,) = await lesson.attempts()
    assert attempt["attempt_state"] == "reconciliation_required"
    assert await lesson.state() == "reconciliation_required"
    assert not [
        event for event in await lesson.events() if event[0] == "attempt_failed"
    ]


@pytest.mark.parametrize("stage", ("processing", "final_check"))
async def test_a_worker_that_lost_its_claim_schedules_nothing(
    lesson, monkeypatch, stage
):
    step, finish, release, state = {
        "processing": (
            "process_recording_media_hls_attempt",
            _remux,
            repository.release_stale_media_work,
            "reconciliation_required",
        ),
        "final_check": (
            STEP["validation"],
            _validate,
            repository.release_stale_postprocessing,
            "ready",
        ),
    }[stage]
    lost = 0

    async def lose_the_claim_once(**kwargs):
        nonlocal lost
        if lost:
            return await finish(**kwargs)
        lost += 1
        assert await lesson.abandon(release)
        raise worker.RecordingMediaStorageFailure("retryable", READ_FAILED)

    monkeypatch.setattr(worker, step, lose_the_claim_once)
    await lesson.run()
    assert lost == 1
    assert await lesson.state() == state
    assert len(await lesson.attempts()) == 1
    assert not [event for event in await lesson.events() if READ_FAILED in event]


async def test_two_workers_make_one_retry_between_them(lesson):
    lesson.store.down = lambda operation, key: operation == "put" and "/hls/" in key
    await lesson.run()
    lesson.store.down = lambda operation, key: False
    await lesson.let_the_wait_pass()
    await asyncio.gather(lesson.run(), lesson.run())
    await lesson.run()
    assert await lesson.state() == "ready"
    assert [row["attempt_state"] for row in await lesson.attempts()] == [
        "failed",
        "succeeded",
    ]
    claims = [event for event in await lesson.events() if event[0] == "attempt_claimed"]
    assert len(claims) == 2


async def test_the_real_tools_finish_a_lesson_after_a_storage_fault(
    database, tmp_path, monkeypatch
):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("real ffmpeg and ffprobe are required for the whole chain")
    source = tmp_path / "recording.mp4"
    await _command(
        *(ffmpeg, "-v", "error", "-nostdin"),
        *("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30"),
        *("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"),
        *("-t", "14", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30"),
        *("-c:a", "aac", "-movflags", "+faststart", str(source)),
    )
    await _promote(database, monkeypatch, source=source, duration_ms=14_000)
    monkeypatch.setattr(worker, "_storage_silence", repeating.StorageSilence("media"))
    runner = tools.PinnedRecordingMediaToolRunner(
        ffmpeg_executable=ffmpeg,
        ffprobe_executable=ffprobe,
        ffmpeg_pin=await _pin(ffmpeg),
        ffprobe_pin=await _pin(ffprobe),
        limits=tools.MediaToolLimits(max_run_timeout_seconds=3600.0),
    )
    async with _pool(database) as pool:
        lesson = Lesson(pool, tmp_path, FaultyStore(), source, runner)
        lesson.store.down = lambda operation, key: operation == "put" and "/hls/" in key
        await lesson.run()
        assert [row["attempt_state"] for row in await lesson.attempts()] == [
            "failed",
            "pending",
        ]
        lesson.store.down = lambda operation, key: False
        await lesson.let_the_wait_pass()
        await lesson.run()
        assert await lesson.state() == "ready"
        family = [key for key in lesson.store.keys() if "/hls/" in key]
        assert len(family) == 4
        assert lesson.leftovers() == []
