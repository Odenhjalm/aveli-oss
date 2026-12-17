from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]
SLOT_PATH = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0041_media_pipeline_event_ledger.sql"
)


def _slot_sql() -> str:
    return SLOT_PATH.read_text(encoding="utf-8")


def test_media_pipeline_event_slot_declares_append_only_guardrails() -> None:
    sql = _slot_sql()

    assert "create table app.media_pipeline_events" in sql
    assert "app.record_media_pipeline_event" in sql
    assert "media_pipeline_events_insert_contract" in sql
    assert "media_pipeline_events_append_only_update" in sql
    assert "media_pipeline_events_append_only_delete" in sql
    assert "raise exception 'media_pipeline_events is append-only'" in sql
    assert "media_pipeline_events_event_type_check" in sql
    assert "media_pipeline_events_pipeline_stage_check" in sql
    assert "media_pipeline_events_severity_check" in sql
    assert "media_pipeline_events_metadata_forbidden_keys_check" in sql


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "signed_url",
        "source_path",
        "playback_object_path",
        "bucket",
        "email",
        "token",
        "local_path",
    ],
)
def test_repository_rejects_forbidden_metadata_keys(forbidden_key: str) -> None:
    from app.repositories import media_pipeline_events

    with pytest.raises(ValueError):
        media_pipeline_events._validate_metadata({forbidden_key: "secret"})


@pytest.mark.anyio
async def test_pipeline_status_route_returns_canonical_read_only_shape(monkeypatch) -> None:
    from app.routes import studio

    media_asset_id = uuid4()

    async def fake_authorize(*, media_asset_id: str, current: dict):
        return {
            "id": media_asset_id,
            "state": "processing",
            "processing_attempts": 1,
            "next_retry_at": None,
        }

    async def fake_status(media_asset_id: str, *, media_asset: dict):
        return {
            "media_asset_id": media_asset_id,
            "asset_state": "processing",
            "pipeline_stage": "transcoding",
            "attempts": 1,
            "next_retry_at": None,
            "last_event": {
                "event_type": "transcode_started",
                "occurred_at": "2026-05-02T12:00:00+00:00",
            },
            "failure": None,
            "observability": {
                "ledger_present": True,
                "source": "durable_event_ledger",
            },
        }

    monkeypatch.setattr(studio, "_authorize_canonical_media_upload_asset", fake_authorize)
    monkeypatch.setattr(
        studio.media_pipeline_events_repo,
        "get_media_pipeline_status",
        fake_status,
    )

    response = await studio.canonical_read_media_asset_pipeline_status(
        UUID(str(media_asset_id)),
        current={"id": str(uuid4())},
    )

    payload = response.model_dump(mode="json")
    assert payload["media_asset_id"] == str(media_asset_id)
    assert payload["asset_state"] == "processing"
    assert payload["pipeline_stage"] == "transcoding"
    assert payload["observability"] == {
        "ledger_present": True,
        "source": "durable_event_ledger",
    }
    leaked = str(payload).lower()
    for forbidden in ("resolved_url", "signed_url", "source_path", "bucket"):
        assert forbidden not in leaked


@pytest.mark.anyio
async def test_ready_transition_emits_ready_event(monkeypatch) -> None:
    from app.repositories import media_assets

    media_asset_id = str(uuid4())
    events: list[dict] = []

    async def fake_get_media_asset(media_id: str):
        return {
            "id": media_id,
            "media_type": "audio",
            "purpose": "lesson_media",
            "state": "processing",
            "processing_attempts": 2,
        }

    async def fake_transition(media_id: str, **kwargs):
        assert kwargs["target_state"] == "ready"
        return {
            "id": media_id,
            "media_type": "audio",
            "purpose": "lesson_media",
            "state": "ready",
        }

    async def fake_record(**kwargs):
        events.append(kwargs)
        return kwargs

    monkeypatch.setattr(media_assets, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(media_assets, "_call_canonical_worker_transition", fake_transition)
    monkeypatch.setattr(
        media_assets.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record,
    )

    result = await media_assets.mark_media_asset_ready_from_worker(
        media_id=media_asset_id,
        playback_object_path=f"media/{media_asset_id}/playback.mp3",
        playback_format="mp3",
    )

    assert result is not None
    assert events == [
        {
            "media_asset_id": media_asset_id,
            "event_type": "ready",
            "pipeline_stage": "ready",
            "asset_state": "ready",
            "attempt_number": 2,
            "emitted_by": "worker",
            "metadata": {
                "media_type": "audio",
                "purpose": "lesson_media",
                "playback_format": "mp3",
            },
        }
    ]


@pytest.mark.anyio
async def test_audio_worker_emits_transcode_lifecycle_events(monkeypatch, tmp_path) -> None:
    from app.services import media_transcode_worker as worker

    media_asset_id = str(uuid4())
    events: list[str] = []

    async def fake_record(**kwargs):
        events.append(kwargs["event_type"])
        return kwargs

    async def fake_materialize_source_file(*, destination: Path, **kwargs):
        destination.write_bytes(b"fake wav bytes")

    async def fake_run_ffmpeg_audio(
        input_path: Path,
        output_path: Path,
        *,
        duration_seconds: float | None = None,
    ):
        assert input_path.exists()
        assert duration_seconds == 42.0
        output_path.write_bytes(b"fake mp3 bytes")

    async def fake_probe_audio_info(path: Path, *, label: str):
        assert path.exists()
        return worker.AudioProbeInfo(
            codec="pcm_s16le" if label == "source" else "mp3",
            duration_seconds=42.0,
            sample_rate=44100,
            channels=2,
            audio_stream_count=1,
            video_stream_count=0,
            cover_art_video_stream_count=0,
        )

    async def fake_store_audio_playback_mp3(**kwargs):
        return False

    async def fake_verify_ready_contract(**kwargs):
        return None

    async def fake_mark_ready_from_worker(**kwargs):
        return {"id": media_asset_id, "state": "ready"}

    async def consume_attempt() -> None:
        events.append("attempt_started")

    monkeypatch.setattr(
        worker.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record,
    )
    monkeypatch.setattr(worker, "_materialize_source_file", fake_materialize_source_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_audio", fake_run_ffmpeg_audio)
    monkeypatch.setattr(worker, "_probe_audio_info", fake_probe_audio_info)
    monkeypatch.setattr(
        worker,
        "_store_audio_playback_mp3",
        fake_store_audio_playback_mp3,
    )
    monkeypatch.setattr(worker, "_verify_ready_contract", fake_verify_ready_contract)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_ready_from_worker,
    )
    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: SimpleNamespace(bucket=bucket),
    )

    await worker._transcode_audio_asset(
        {
            "id": media_asset_id,
            "media_type": "audio",
            "purpose": "lesson_media",
            "original_filename": "source.wav",
            "original_object_path": f"media/source/audio/{media_asset_id}.wav",
            "ingest_format": "wav",
            "state": "processing",
            "processing_attempts": 0,
            "storage_bucket": "media-source",
        },
        consume_attempt,
    )

    assert events == [
        "source_materialized",
        "attempt_started",
        "transcode_started",
        "transcode_completed",
        "derived_upload_completed",
    ]


@pytest.mark.anyio
async def test_worker_failure_is_terminal_and_not_requeued(monkeypatch) -> None:
    from app.services import media_transcode_worker as worker

    failed: list[dict] = []

    async def fake_record(**kwargs):
        return kwargs

    async def fake_increment_processing_attempts(*, media_id: str):
        return None

    async def fake_transcode_asset(asset: dict, consume_attempt):
        await consume_attempt()
        raise RuntimeError("ffmpeg failed")

    async def fake_mark_failed(**kwargs):
        failed.append(kwargs)

    async def fail_if_deferred(**kwargs):
        raise AssertionError("failed assets must not be requeued")

    monkeypatch.setattr(
        worker.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(worker, "_transcode_asset", fake_transcode_asset)
    monkeypatch.setattr(worker.media_assets_repo, "mark_media_asset_failed", fake_mark_failed)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        fail_if_deferred,
    )

    await worker._process_asset(
        {
            "id": str(uuid4()),
            "media_type": "audio",
            "purpose": "lesson_media",
            "ingest_format": "wav",
            "state": "processing",
            "processing_attempts": 0,
        }
    )

    assert len(failed) == 1
    assert failed[0]["error_message"] == "ffmpeg failed"


@pytest.mark.anyio
async def test_mcp_trace_prefers_durable_event_ledger(monkeypatch) -> None:
    from app.services import media_control_plane_observability as observability

    media_asset_id = str(uuid4())

    async def fake_snapshot(asset_id: str):
        return {
            "asset_id": asset_id,
            "state_classification": "in_progress",
            "detected_inconsistencies": [],
            "asset": {"asset_id": asset_id, "state": "processing"},
            "lesson_media_references": [],
            "runtime_projection": None,
            "storage_verification": {},
            "correlation": {"state_transitions": []},
            "truncation": {},
            "raw": {
                "asset_rows": [],
                "lesson_media_rows": [],
                "runtime_rows": [],
            },
        }

    async def fake_events(asset_id: str, *, limit: int):
        return [
            {
                "event_id": str(uuid4()),
                "event_sequence": 1,
                "media_asset_id": asset_id,
                "event_type": "transcode_started",
                "pipeline_stage": "transcoding",
                "asset_state": "processing",
                "attempt_number": 1,
                "next_retry_at": None,
                "failure_reason": None,
                "emitted_by": "worker",
                "severity": "info",
                "occurred_at": "2026-05-02T12:00:00+00:00",
                "metadata": {"target_format": "mp3"},
            }
        ]

    async def fake_failures(**kwargs):
        return []

    monkeypatch.setattr(observability, "_collect_asset_snapshot", fake_snapshot)
    monkeypatch.setattr(
        observability.media_pipeline_events_repo,
        "list_media_pipeline_events_for_asset",
        fake_events,
    )
    monkeypatch.setattr(
        observability.media_resolution_failures_repo,
        "list_recent_media_resolution_failures",
        fake_failures,
    )
    monkeypatch.setattr(observability.log_buffer, "list_events", lambda **kwargs: [])

    result = await observability.trace_asset_lifecycle(media_asset_id)

    assert result["timeline_mode"] == "durable_event_ledger"
    assert result["state_transitions"][0]["source"] == "media_pipeline_events"
    assert result["durable_pipeline_events"][0]["event_type"] == "transcode_started"
