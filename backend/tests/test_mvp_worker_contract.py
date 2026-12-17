from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import signal
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.bootstrap import baseline_v2, run_worker
from app.repositories import media_assets as media_assets_repo
from app.services import course_drip_worker, mvp_worker, practice_report_retention


def _v2_slot_text(filename: str) -> str:
    for path in baseline_v2._slot_paths():
        if path.name == filename:
            return path.read_text(encoding="utf-8")
    raise AssertionError(f"Baseline V2 lock does not contain {filename}")


def test_media_worker_selected_columns_are_materialized_by_baseline() -> None:
    slot_v2_0003 = _v2_slot_text("V2_0003_media_assets.sql")
    slot_v2_0013 = _v2_slot_text("V2_0013_workers.sql")
    slot_v2_0015 = _v2_slot_text("V2_0015_media_worker_lifecycle_functions.sql")
    slot_v2_0042 = _v2_slot_text("V2_0042_media_asset_failure_lifecycle.sql")
    baseline_sql = (
        f"{slot_v2_0003}\n{slot_v2_0013}\n{slot_v2_0015}\n{slot_v2_0042}"
    ).lower()

    for column in {
        "id",
        "media_type",
        "purpose",
        "original_object_path",
        "ingest_format",
        "state",
        *media_assets_repo._QUEUE_SUPPORT_REQUIRED_COLUMNS,
    }:
        assert column in baseline_sql

    worker_sql = media_assets_repo._MEDIA_TRANSCODE_WORKER_SQL
    assert "processing_attempts" in worker_sql
    assert "storage_bucket" not in worker_sql
    assert "original_filename" not in worker_sql
    assert "course_id" not in worker_sql


def test_media_repository_lifecycle_mutations_use_db_functions_only() -> None:
    source = Path(media_assets_repo.__file__).read_text(encoding="utf-8").lower()

    assert "update app.media_assets" not in source
    assert "canonical_worker_transition_media_asset" in source
    assert "canonical_worker_lock_media_asset_for_processing" in source
    assert "canonical_worker_release_stale_media_asset_locks" in source
    assert "canonical_worker_defer_media_asset_processing" in source
    assert "canonical_worker_increment_media_asset_attempts" in source


def test_course_drip_worker_uses_identity_lesson_access_worker_signature() -> None:
    source = Path(course_drip_worker.__file__).read_text(encoding="utf-8")
    normalized = " ".join(source.split())
    worker_function = "canonical_worker_grant_due_enrollment_lesson_access"
    legacy_one_argument_call = f"{worker_function}(%s)"
    legacy_count_alias = "advanced" + "_count"

    assert f"{worker_function}(%s, %s)" in normalized
    assert legacy_one_argument_call not in normalized
    assert "canonical_worker_advance_course_enrollment_drip" not in normalized
    assert legacy_count_alias not in normalized


def test_mvp_worker_process_uses_bounded_recording_provider_worker() -> None:
    source = Path(mvp_worker.__file__).read_text(encoding="utf-8")
    fly_config = Path("fly.toml").read_text(encoding="utf-8")

    assert "media_transcode_worker.start_worker" in source
    assert "course_drip_worker.start_worker" in source
    assert "gathering_recording_worker.start_worker" in source
    assert "gathering_recording_artifact_worker.start_worker" in source
    assert "gathering_recording_media_worker.start_worker" in source
    assert "gathering_recording_media_worker.stop_worker" in source
    assert "gathering_recording_artifact_worker.stop_worker" in source
    assert "provider_evidence_interpreter_worker" not in source
    assert "enabled=settings.recording_provider_runtime_enabled" in source
    assert "enabled=settings.recording_artifact_worker_enabled" in source
    assert "enabled=settings.recording_media_worker_enabled" in source
    assert "livekit" not in source.lower()
    # Recording and billing are distinct workers in the same Fly process.
    assert "education_membership_billing_worker.start_worker()" in source
    assert "second_subscription_cancellation.start_worker()" in source
    assert "second_subscription_cancellation.stop_worker()" in source

    assert "python -m backend.bootstrap.run_worker" in fly_config
    assert "RUN_MEDIA_WORKER=true" in fly_config
    assert "RUN_COURSE_DRIP_WORKER=true" in fly_config
    assert "RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER=false" in fly_config

    worker_bootstrap = Path("backend/bootstrap/run_worker.py").read_text(encoding="utf-8")
    assert "ensure_runtime_execution_ready()" in worker_bootstrap
    assert "verify_v2_runtime(" in worker_bootstrap
    assert "WORKER_BOOTSTRAP_START" in worker_bootstrap
    assert "WORKER_BOOTSTRAP_GATE_OK" in worker_bootstrap
    assert "WORKER_RUNTIME_VERIFY_START" in worker_bootstrap
    assert "WORKER_RUNTIME_VERIFY_OK" in worker_bootstrap
    assert (
        'os.environ.setdefault("RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER", "false")'
        in worker_bootstrap
    )
    assert "MVP_WORKER_START" in worker_bootstrap
    assert 'runpy.run_module("app.services.mvp_worker", run_name="__main__")' in worker_bootstrap

    assert "MVP_WORKER_START" in source
    media_worker = Path("backend/app/services/media_transcode_worker.py").read_text(
        encoding="utf-8"
    )
    assert "MEDIA_TRANSCODE_WORKER_START" in media_worker


@pytest.mark.anyio("asyncio")
async def test_mvp_worker_starts_and_stops_recording_artifact_worker(
    monkeypatch,
) -> None:
    from app import db as app_db

    pool_open = AsyncMock()
    pool_close = AsyncMock()
    admission = AsyncMock()

    @asynccontextmanager
    async def connection():
        yield "admission connection"

    pool = SimpleNamespace(open=pool_open, close=pool_close, connection=connection)
    monkeypatch.setattr(
        practice_report_retention, "require_practice_terms_erasure_ready", admission
    )
    artifact_start = AsyncMock()
    artifact_stop = AsyncMock()
    media_start = AsyncMock()
    media_stop = AsyncMock()
    audience_start = AsyncMock()
    audience_stop = AsyncMock()
    monkeypatch.setattr(mvp_worker.teacher_student_import_audience_worker, "start_worker", audience_start)
    monkeypatch.setattr(mvp_worker.teacher_student_import_audience_worker, "stop_worker", audience_stop)

    async def stop_worker_loop(_seconds: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(app_db, "pool", pool)
    monkeypatch.setattr(mvp_worker.asyncio, "sleep", stop_worker_loop)
    monkeypatch.setattr(
        mvp_worker.media_transcode_worker,
        "start_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.media_transcode_worker,
        "stop_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.course_drip_worker,
        "start_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.course_drip_worker,
        "stop_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.notifications_dispatcher_worker,
        "start_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.notifications_dispatcher_worker,
        "stop_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_worker,
        "start_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_worker,
        "stop_worker",
        AsyncMock(),
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_artifact_worker,
        "start_worker",
        artifact_start,
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_artifact_worker,
        "stop_worker",
        artifact_stop,
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_media_worker,
        "start_worker",
        media_start,
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_media_worker,
        "stop_worker",
        media_stop,
    )

    with pytest.raises(asyncio.CancelledError):
        await mvp_worker._run_worker_forever()

    audience_start.assert_awaited_once_with(verification_mode=bool(mvp_worker.settings.runtime_verify_no_write))
    audience_stop.assert_awaited_once()
    pool_open.assert_awaited_once_with(wait=True)
    admission.assert_awaited_once_with("admission connection")
    artifact_start.assert_awaited_once_with(
        enabled=mvp_worker.settings.recording_artifact_worker_enabled,
        poll_interval_seconds=(
            mvp_worker.settings.recording_artifact_worker_interval_seconds
        ),
        batch_size=mvp_worker.settings.recording_artifact_worker_batch_size,
    )
    media_start.assert_awaited_once_with(
        enabled=mvp_worker.settings.recording_media_worker_enabled,
        poll_interval_seconds=mvp_worker.settings.recording_media_worker_interval_seconds,
        batch_size=mvp_worker.settings.recording_media_worker_batch_size,
    )
    media_stop.assert_awaited_once_with()
    artifact_stop.assert_awaited_once_with()
    pool_close.assert_awaited_once_with()


# The production entry point, with every worker replaced by one that only says
# when it was started and stopped.  Stopping a recording worker takes a moment.
_WORKER_PROCESS = """
import asyncio, runpy, sys
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, sys.argv[1])
from app import db
from app.services import mvp_worker, practice_report_retention

def stand_in(name):
    async def start_worker(**_):
        print("started", name, flush=True)
    async def stop_worker():
        if [name] == sys.argv[2:3]:
            raise RuntimeError("synthetic")
        if [name] == sys.argv[3:4]:
            await asyncio.sleep(600)
        if name.startswith("gathering_recording_"):
            await asyncio.sleep(0.2)
        print("stopped", name, flush=True)
    return start_worker, stop_worker

@asynccontextmanager
async def connection():
    yield None

async def close():
    print("stopped pool", flush=True)

for name, module in list(vars(mvp_worker).items()):
    if hasattr(module, "start_worker") and hasattr(module, "stop_worker"):
        module.start_worker, module.stop_worker = stand_in(name)
practice_report_retention.require_practice_terms_erasure_ready = AsyncMock()
db.pool = SimpleNamespace(open=AsyncMock(), close=close, connection=connection)
runpy.run_module("app.services.mvp_worker", run_name="__main__")
"""


async def _running_worker(
    *, fails: str = "", hangs: str = ""
) -> tuple[asyncio.subprocess.Process, set[str]]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        *("-c", _WORKER_PROCESS, str(Path("backend").resolve()), fails, hangs),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert process.stdout is not None
    started: set[str] = set()
    while "teacher_student_import_audience_worker" not in started:
        line = await asyncio.wait_for(process.stdout.readline(), timeout=60)
        assert line, started
        started.add(line.decode().strip().removeprefix("started "))
    return process, started


@pytest.mark.anyio("asyncio")
@pytest.mark.skipif(sys.platform == "win32", reason="Fly and SIGTERM are POSIX")
@pytest.mark.parametrize("fails", ("", "gathering_recording_media_worker"))
async def test_the_signal_a_release_sends_stops_the_recording_workers_first(
    fails,
) -> None:
    """`fly.toml` says SIGTERM, which ends a Python process without any cleanup."""

    process, started = await _running_worker(fails=fails)
    process.send_signal(signal.SIGTERM)
    rest, _ = await asyncio.wait_for(process.communicate(), timeout=30)

    stopped = [line.removeprefix("stopped ") for line in rest.decode().splitlines()]
    recording = {"gathering_recording_media_worker", "gathering_recording_artifact_worker"}
    first = recording - {fails}
    assert set(stopped[: len(first)]) == first
    assert stopped[-1] == "pool"
    # Nothing that was started is left running when the pool closes.
    assert started - {fails} == set(stopped[:-1])
    # Whoever asks how the process ended gets the answer it got before.
    assert process.returncode == 128 + signal.SIGTERM


@pytest.mark.anyio("asyncio")
@pytest.mark.skipif(sys.platform == "win32", reason="Fly and SIGTERM are POSIX")
async def test_a_second_signal_ends_the_process_at_once() -> None:
    process, _ = await _running_worker(hangs="gathering_recording_media_worker")
    process.send_signal(signal.SIGTERM)
    assert process.stdout is not None
    line = await asyncio.wait_for(process.stdout.readline(), timeout=30)
    assert line == b"stopped gathering_recording_artifact_worker\n"

    process.send_signal(signal.SIGTERM)
    assert await asyncio.wait_for(process.wait(), timeout=30) == -signal.SIGTERM


@pytest.mark.anyio("asyncio")
async def test_a_recording_step_that_does_not_stop_holds_up_nobody(
    monkeypatch, caplog
) -> None:
    async def hangs() -> None:
        await asyncio.sleep(600)

    async def fails() -> None:
        raise RuntimeError("synthetic")

    monkeypatch.setattr(
        mvp_worker.gathering_recording_media_worker, "stop_worker", hangs
    )
    monkeypatch.setattr(
        mvp_worker.gathering_recording_artifact_worker, "stop_worker", fails
    )
    monkeypatch.setattr(mvp_worker, "RECORDING_STOP_SECONDS", 0.05)

    await asyncio.wait_for(mvp_worker._stop_recording_workers(), timeout=10)

    failed, unfinished = [r for r in caplog.records if r.levelname == "ERROR"]
    assert failed.message == "MVP_WORKER_RECORDING_STOP_FAILED"
    assert unfinished.message == "MVP_WORKER_RECORDING_STOP_UNFINISHED"
    assert unfinished.recording_steps_still_stopping == 1


def test_fly_sends_the_signal_the_worker_listens_for() -> None:
    settings = Path("fly.toml").read_text(encoding="utf-8")
    assert 'kill_signal = "SIGTERM"' in settings
    assert 'kill_timeout = "60s"' in settings
    # All other workers stop inside what is left.
    assert mvp_worker.RECORDING_STOP_SECONDS <= 40


def test_worker_runtime_verification_uses_bounded_database_timeouts(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_verify_v2_runtime(**kwargs):
        captured.update(kwargs)
        return {"schema_hash": "hash", "counts": {}}

    monkeypatch.setattr(run_worker, "verify_v2_runtime", fake_verify_v2_runtime)

    status = run_worker._verify_runtime_with_worker_timeouts()

    assert status["schema_hash"] == "hash"
    assert (
        captured["connect_timeout"]
        == run_worker.WORKER_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS
    )
    options = str(captured["connect_options"])
    assert (
        f"statement_timeout={run_worker.WORKER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS}"
        in options
    )
    assert f"lock_timeout={run_worker.WORKER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS}" in options
    assert "default_transaction_read_only" not in options
    assert (
        "idle_in_transaction_session_timeout="
        f"{run_worker.WORKER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS}"
    ) in options


def test_worker_runtime_idle_transaction_timeout_exceeds_wall_timeout() -> None:
    assert (
        run_worker.WORKER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS
        > run_worker.WORKER_RUNTIME_VERIFY_WALL_TIMEOUT_SECONDS * 1_000
    )


def test_backend_lifespan_excludes_paused_livekit_worker() -> None:
    source = Path("backend/app/main.py").read_text(encoding="utf-8")

    assert '"livekit_webhooks"' not in source
    assert "livekit_events.start_worker" not in source
