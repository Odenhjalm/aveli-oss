
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.repositories import media_assets as media_assets_repo
from app.services import media_transcode_worker as worker

_FFMPEG = shutil.which("ffmpeg")
_FFPROBE = shutil.which("ffprobe")

requires_ffmpeg = pytest.mark.skipif(
    _FFMPEG is None or _FFPROBE is None,
    reason="ffmpeg and ffprobe are required to prove the teacher presence background crop",
)

_MARKER_SIZE = 16
_BASE_RGB = (0x33, 0x66, 0x99)


def _render_fixture(path: Path, *, width: int, height: int) -> Path:
    """A flat blue frame with a red 16x16 marker at the exact source centre."""
    assert _FFMPEG is not None
    subprocess.run(
        [
            _FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x336699:s={width}x{height}",
            "-vf",
            (
                f"drawbox=x=iw/2-{_MARKER_SIZE // 2}:y=ih/2-{_MARKER_SIZE // 2}"
                f":w={_MARKER_SIZE}:h={_MARKER_SIZE}:color=red:t=fill"
            ),
            "-frames:v",
            "1",
            "-update",
            "1",
            str(path),
        ],
        check=True,
    )
    return path


def _ffprobe_dimensions(path: Path) -> tuple[int, int]:
    assert _FFPROBE is not None
    completed = subprocess.run(
        [
            _FFPROBE,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    width, height = completed.stdout.strip().split(",")[:2]
    return int(width), int(height)


def _is_red(pixel: tuple[int, int, int]) -> bool:
    red, green, blue = pixel
    return red > 200 and green < 60 and blue < 60


def _is_base(pixel: tuple[int, int, int]) -> bool:
    return all(abs(channel - expected) < 16 for channel, expected in zip(pixel, _BASE_RGB))


@requires_ffmpeg
@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("width", "height"),
    [(640, 360), (1279, 720), (1280, 719)],
)
async def test_source_below_1280x720_is_refused_before_ffmpeg(
    tmp_path: Path, width: int, height: int
) -> None:
    source = tmp_path / "source.png"
    # ffmpeg's color filter can round odd dimensions down before PNG encoding.
    with Image.new("RGB", (width, height), _BASE_RGB) as image:
        image.save(source)
    assert _ffprobe_dimensions(source) == (width, height)
    output = tmp_path / "background.jpg"

    with pytest.raises(worker.TeacherPresenceBackgroundTooSmallError) as excinfo:
        await worker._run_ffmpeg_teacher_presence_background(source, output)

    assert f"{width}x{height}" in str(excinfo.value)
    assert not output.exists()


@requires_ffmpeg
@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("width", "height", "uncentred_marker"),
    [
        # Taller than 16:9: a top-anchored crop would leave the marker at y=600.
        (1920, 1200, (960, 600)),
        # Wider than 16:9: a left-anchored crop would leave the marker at x≈1296.
        (3840, 1600, (1296, 540)),
        # Exactly the gate: passes and is upscaled without cropping.
        (1280, 720, (960, 540)),
    ],
)
async def test_source_is_centre_cropped_to_16_9_and_scaled_to_1920x1080(
    tmp_path: Path,
    width: int,
    height: int,
    uncentred_marker: tuple[int, int],
) -> None:
    source = _render_fixture(tmp_path / "source.png", width=width, height=height)
    output = tmp_path / "background.jpg"

    await worker._run_ffmpeg_teacher_presence_background(source, output)

    assert _ffprobe_dimensions(output) == (1920, 1080)
    with Image.open(output) as image:
        pixels = image.convert("RGB").load()
        centre = pixels[960, 540]
        assert _is_red(centre), centre
        # The marker is small; just outside it the base colour must show,
        # which proves the marker was not smeared by a wrong scale.
        assert _is_base(pixels[960 - 40, 540]), pixels[960 - 40, 540]
        assert _is_base(pixels[960, 540 - 40]), pixels[960, 540 - 40]
        assert _is_base(pixels[0, 0]), pixels[0, 0]
        assert _is_base(pixels[1919, 1079]), pixels[1919, 1079]
        if uncentred_marker != (960, 540):
            off_x, off_y = uncentred_marker
            assert _is_base(pixels[off_x, off_y]), pixels[off_x, off_y]


def test_failure_reason_constant_lives_in_media_assets_repo() -> None:
    assert (
        media_assets_repo.TEACHER_PRESENCE_BACKGROUND_TOO_SMALL_REASON
        == "teacher_presence_background_too_small"
    )


class _DummyStorage:
    def __init__(self, bucket: str):
        self.bucket = bucket


@requires_ffmpeg
@pytest.mark.anyio("asyncio")
async def test_process_asset_fails_too_small_background_with_reason_code(
    tmp_path: Path, monkeypatch
) -> None:
    source = _render_fixture(tmp_path / "small.png", width=640, height=360)
    calls: dict[str, object] = {}

    async def fake_materialize_source_file(*, asset, source_storage, source_path, destination):
        shutil.copyfile(source, destination)

    async def fake_increment_processing_attempts(*, media_id):
        calls["incremented"] = media_id

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    async def fake_record_pipeline_event(*args, **kwargs):
        return None

    async def forbidden_run_ffmpeg_cover(input_path, output_path):
        raise AssertionError("shared cover transcode must not run for teacher presence images")

    monkeypatch.setattr(worker, "_materialize_source_file", fake_materialize_source_file)
    monkeypatch.setattr(worker, "_record_pipeline_event", fake_record_pipeline_event)
    monkeypatch.setattr(worker, "_run_ffmpeg_cover", forbidden_run_ffmpeg_cover)
    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: _DummyStorage(bucket)
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo, "mark_media_asset_failed", fake_mark_media_asset_failed
    )

    await worker._process_asset(
        {
            "id": "presence-small",
            "processing_attempts": 0,
            "media_type": "image",
            "purpose": "teacher_presence_asset",
            "original_object_path": "media/presence-small/source",
            "storage_bucket": "course-media",
        }
    )

    assert calls["incremented"] == "presence-small"
    failed = calls["failed"]
    assert isinstance(failed, dict)
    assert failed["media_id"] == "presence-small"
    assert failed["failure_reason"] == "teacher_presence_background_too_small"
    assert "640x360" in str(failed["error_message"])


@requires_ffmpeg
@pytest.mark.anyio("asyncio")
async def test_process_asset_transcodes_background_only_through_dedicated_function(
    tmp_path: Path, monkeypatch
) -> None:
    source = _render_fixture(tmp_path / "wide.png", width=3840, height=1600)
    captured_output = tmp_path / "captured.jpg"
    calls: dict[str, object] = {}

    async def fake_materialize_source_file(*, asset, source_storage, source_path, destination):
        shutil.copyfile(source, destination)

    async def fake_increment_processing_attempts(*, media_id):
        calls["incremented"] = media_id

    async def fake_mark_media_asset_failed(**kwargs):
        raise AssertionError(f"unexpected failure: {kwargs}")

    async def fake_record_pipeline_event(*args, **kwargs):
        return None

    async def forbidden_run_ffmpeg_cover(input_path, output_path):
        raise AssertionError("shared cover transcode must not run for teacher presence images")

    async def fake_upload_derived_file(*, asset, storage, object_path, source, **kwargs):
        shutil.copyfile(source, captured_output)
        calls["upload_object_path"] = object_path

    async def fake_verify_ready_contract(**kwargs):
        calls["verified"] = True

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return {"id": kwargs["media_id"], "state": "ready"}

    monkeypatch.setattr(worker, "_materialize_source_file", fake_materialize_source_file)
    monkeypatch.setattr(worker, "_record_pipeline_event", fake_record_pipeline_event)
    monkeypatch.setattr(worker, "_run_ffmpeg_cover", forbidden_run_ffmpeg_cover)
    monkeypatch.setattr(worker, "_upload_derived_file", fake_upload_derived_file)
    monkeypatch.setattr(worker, "_verify_ready_contract", fake_verify_ready_contract)
    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: _DummyStorage(bucket)
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo, "mark_media_asset_failed", fake_mark_media_asset_failed
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    await worker._process_asset(
        {
            "id": "presence-wide",
            "processing_attempts": 0,
            "media_type": "image",
            "purpose": "teacher_presence_asset",
            "original_object_path": "media/presence-wide/source",
            "storage_bucket": "course-media",
        }
    )

    assert calls["incremented"] == "presence-wide"
    assert calls["verified"] is True
    assert str(calls["upload_object_path"]).endswith("media/presence-wide/playback.jpg")
    assert _ffprobe_dimensions(captured_output) == (1920, 1080)
    with Image.open(captured_output) as image:
        pixels = image.convert("RGB").load()
        assert _is_red(pixels[960, 540]), pixels[960, 540]
        assert _is_base(pixels[1296, 540]), pixels[1296, 540]


@pytest.mark.anyio("asyncio")
async def test_run_ffmpeg_cover_command_is_unchanged(tmp_path: Path, monkeypatch) -> None:
    input_path = tmp_path / "cover_source"
    input_path.write_bytes(b"not-really-an-image")
    output_path = tmp_path / "cover.jpg"
    commands: list[list[str]] = []

    async def fake_run_subprocess(command, *, label, timeout_seconds, allow_nonzero=False):
        commands.append(list(command))
        output_path.write_bytes(b"jpeg-bytes")
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_cover(input_path, output_path)

    assert commands == [
        [
            worker._ffmpeg_executable(),
            "-hide_banner",
            "-nostdin",
            "-y",
            "-i",
            str(input_path),
            "-map_metadata",
            "-1",
            "-vf",
            "scale='min(1920,iw)':-2",
            "-q:v",
            "3",
            "-frames:v",
            "1",
            "-update",
            "1",
            str(output_path),
        ]
    ]


@pytest.mark.anyio("asyncio")
async def test_run_ffmpeg_teacher_presence_background_command_shape(
    tmp_path: Path, monkeypatch
) -> None:
    input_path = tmp_path / "background_source"
    input_path.write_bytes(b"not-really-an-image")
    output_path = tmp_path / "background.jpg"
    commands: list[list[str]] = []

    async def fake_run_subprocess(command, *, label, timeout_seconds, allow_nonzero=False):
        commands.append(list(command))
        if label.startswith("ffprobe"):
            return 0, '{"streams": [{"width": 2560, "height": 1440}]}', ""
        output_path.write_bytes(b"jpeg-bytes")
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)
    monkeypatch.setattr(worker, "_ffprobe_executable", lambda: "ffprobe")

    await worker._run_ffmpeg_teacher_presence_background(input_path, output_path)

    assert len(commands) == 2
    assert commands[0][0] == "ffprobe"
    assert commands[1] == [
        worker._ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(input_path),
        "-map_metadata",
        "-1",
        "-vf",
        "crop='min(iw,ih*16/9)':'min(ih,iw*9/16)',scale=1920:1080",
        "-q:v",
        "3",
        "-frames:v",
        "1",
        "-update",
        "1",
        str(output_path),
    ]
