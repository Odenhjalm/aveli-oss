
from __future__ import annotations

import asyncio
import json
import shutil

import pytest

from app.services import recording_media_tool_runner as tools

pytestmark = pytest.mark.anyio("asyncio")


async def _command(*command: str) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
    assert process.returncode == 0, f"synthetic tool failed: {len(stderr)} stderr bytes"
    return stdout


async def _pin(executable: str) -> tools.MediaToolIdentityPin:
    lines = (await _command(executable, "-version")).decode().splitlines()
    configuration = next(line for line in lines if line.startswith("configuration:"))
    return tools.MediaToolIdentityPin(
        lines[0].split()[2], tools.configuration_line_sha256(configuration)
    )


async def test_two_video_threads_preserve_all_per_stream_timestamps_and_eof(tmp_path):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("real ffmpeg and ffprobe are required for frame parity")
    entry = tmp_path / "index.m3u8"
    await _command(
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x180:rate=30",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000",
        "-t",
        "4",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-g",
        "30",
        "-bf",
        "2",
        "-sc_threshold",
        "0",
        "-c:a",
        "aac",
        "-f",
        "hls",
        "-hls_time",
        "1",
        "-hls_list_size",
        "0",
        "-hls_playlist_type",
        "vod",
        "-hls_flags",
        "independent_segments",
        "-hls_segment_filename",
        str(tmp_path / "segment_%03d.ts"),
        str(entry),
    )
    sequences = []
    for threads in ("1", "2"):
        payload = json.loads(
            await _command(
                ffprobe,
                "-v",
                "error",
                "-threads:v",
                threads,
                "-show_frames",
                "-show_entries",
                "frame=media_type,stream_index,pts_time,pict_type",
                "-of",
                "json",
                str(entry),
            )
        )
        streams = {}
        for frame in payload["frames"]:
            key = (frame["media_type"], frame["stream_index"])
            streams.setdefault(key, []).append(frame["pts_time"])
        assert any(frame.get("pict_type") == "B" for frame in payload["frames"])
        sequences.append(streams)
    assert sequences[0] == sequences[1]
    video = next(
        values for (kind, _), values in sequences[1].items() if kind == "video"
    )
    audio = next(
        values for (kind, _), values in sequences[1].items() if kind == "audio"
    )
    assert len(video) == 120
    assert len(audio) > 180
    assert float(video[-1]) - float(video[0]) == pytest.approx(119 / 30, abs=1e-5)
    runner = tools.PinnedRecordingMediaToolRunner(
        ffmpeg_executable=ffmpeg,
        ffprobe_executable=ffprobe,
        ffmpeg_pin=await _pin(ffmpeg),
        ffprobe_pin=await _pin(ffprobe),
    )
    actual = await runner.probe(entry, include_timestamp_evidence=True)
    assert actual.timestamp_evidence == tools.MediaTimestampEvidence(
        video_stream_count=1,
        audio_stream_count=1,
        video_timestamp_count=len(video),
        audio_timestamp_count=len(audio),
        timestamps_finite=True,
        timestamps_monotonic=True,
    )
