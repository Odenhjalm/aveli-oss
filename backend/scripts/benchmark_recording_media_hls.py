
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4

import pytest

from app.config import settings
from app.services import gathering_recording_media_worker as worker
from app.services import recording_media_hls as hls
from app.services import recording_media_tool_runner as media_tools
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
)
from app.services.recording_source_object_storage import (
    ListedObject,
    ObjectBody,
    ObjectHead,
    RecordingSourceObjectStorageError,
    StoredObject,
)
from tests.test_canonical_recording_media_worker_rp4i import FakePool
from tests.test_canonical_recording_media_delivery_adapters_rp4i import Repository


pytestmark = pytest.mark.anyio("asyncio")
def _tool(name: str) -> str:
    location = shutil.which(name)
    if not location:
        raise RuntimeError(f"Install {name} and place it on PATH before this benchmark")
    return str(Path(location).resolve())


class DiskObjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.paths: dict[str, Path] = {}

    async def put_object(self, key, *, source_path, content_type):
        target = self.root / str(len(self.paths))
        shutil.copyfile(source_path, target)
        self.paths[key] = target
        with target.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return StoredObject(key, digest, target.stat().st_size)

    def require(self, key):
        if key not in self.paths:
            raise RecordingSourceObjectStorageError(
                "rejected", "artifact_source_conclusively_absent"
            )
        return self.paths[key]

    async def get_object_bytes(self, key, *, byte_range=None):
        path = self.require(key)
        with path.open("rb") as stream:
            if byte_range is None:
                content = stream.read()
                return ObjectBody(content, path.stat().st_size, None, None)
            start, end = byte_range
            stream.seek(start)
            return ObjectBody(
                stream.read(end - start + 1), path.stat().st_size, start, end
            )

    async def iter_object(self, key):
        path = self.require(key)
        with path.open("rb") as stream:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk

    async def head_object(self, key):
        return ObjectHead(self.require(key).stat().st_size)

    async def list_prefix(self, prefix):
        return tuple(
            ListedObject(key, path.stat().st_size)
            for key, path in sorted(self.paths.items())
            if key.startswith(prefix)
        )

    async def delete_object(self, key):
        path = self.paths.pop(key, None)
        if path is not None:
            path.unlink()


def _pin(executable: str) -> media_tools.MediaToolIdentityPin:
    result = subprocess.run(
        [executable, "-version"], capture_output=True, text=True, timeout=10, check=True
    )
    lines = result.stdout.splitlines()
    configuration = next(line for line in lines if line.startswith("configuration:"))
    return media_tools.MediaToolIdentityPin(
        lines[0].split()[2], media_tools.configuration_line_sha256(configuration)
    )


async def test_full_recording_media_chain_timing() -> None:
    duration = int(os.environ.get("H4_BENCHMARK_SECONDS", "3300"))
    assert 6 <= duration <= 9000
    ffmpeg_path, ffprobe_path = _tool("ffmpeg"), _tool("ffprobe")
    ffmpeg_pin, ffprobe_pin = _pin(ffmpeg_path), _pin(ffprobe_path)
    timings: list[dict[str, object]] = []

    @contextmanager
    def measured(stage: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed = time.perf_counter() - start
            timings.append({"stage": stage, "seconds": round(elapsed, 6)})
            print(f'TIMING {stage}: {elapsed:.3f} s', flush=True)

    class Runner(media_tools.PinnedRecordingMediaToolRunner):
        async def probe(self, target, *, include_timestamp_evidence=False):
            label = "output_probe" if include_timestamp_evidence else "source_probe"
            with measured(label):
                return await super().probe(
                    target, include_timestamp_evidence=include_timestamp_evidence
                )

        async def run(self, command, *, timeout_seconds):
            label = (
                "packaging" if "-hls_segment_filename" in command else "terminal_decode"
            )
            with measured(label):
                await super().run(command, timeout_seconds=timeout_seconds)

    runner = Runner(
        ffmpeg_executable=ffmpeg_path,
        ffprobe_executable=ffprobe_path,
        ffmpeg_pin=ffmpeg_pin,
        ffprobe_pin=ffprobe_pin,
        limits=media_tools.MediaToolLimits(
            max_run_timeout_seconds=settings.recording_media_processing_timeout_seconds
        ),
    )
    phase_seconds: dict[str, float] = {}
    with tempfile.TemporaryDirectory(prefix="aveli-h4-media-", dir="/tmp") as temporary:
        root = Path(temporary)
        seed, source = root / "seed.mp4", root / "source.mp4"
        with measured("fixture_generation"):
            recipe = [
                ffmpeg_path,
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1920x1080:rate=30",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000",
                "-t",
                "10",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-b:v",
                "3000k",
                "-pix_fmt",
                "yuv420p",
                "-g",
                "60",
                "-keyint_min",
                "60",
                "-sc_threshold",
                "0",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                str(seed),
            ]
            for command in (
                recipe,
                [
                    ffmpeg_path,
                    "-nostdin",
                    "-v",
                    "error",
                    "-stream_loop",
                    str(math.ceil(duration / 10) - 1),
                    "-i",
                    str(seed),
                    "-t",
                    str(duration),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(source),
                ],
            ):
                result = subprocess.run(command, capture_output=True, timeout=1800)
                assert (
                    result.returncode == 0
                ), 'Local fixture generation failed.'
        source_size = source.stat().st_size
        media_id, attempt_id, family_id = (str(uuid4()) for _ in range(3))
        (root / "objects").mkdir()
        storage = ProtectedRecordingMediaStorage(
            store=DiskObjectStore(root / "objects"), work_root=root / "leases"
        )
        chain_start = time.perf_counter()
        processing_start = chain_start
        with measured("source_identity_and_hash"):
            with source.open("rb") as stream:
                source_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        await runner.probe(source, include_timestamp_evidence=False)
        with measured("ingest_and_integrity"):
            ingested = await storage.ingest_source(
                media_id=media_id,
                source_path=source,
                expected_sha256=source_digest,
                expected_byte_count=source_size,
            )
        async with storage.open_protected_object(
            storage_locator=ingested.storage_locator
        ) as local:
            processed = await hls.process_recording_media_hls_attempt(
                source_path=local,
                workspace_root=root / "hls",
                media_identity=media_id,
                attempt_identity=attempt_id,
                accepted_source_duration_seconds=float(duration),
                runner=runner,
                ffmpeg_executable=ffmpeg_path,
                timeout_seconds=float(
                    settings.recording_media_processing_timeout_seconds
                ),
            )
        with measured("placement_and_integrity"):
            stored = await storage.publish_hls_family(
                media_id=media_id,
                attempt_id=attempt_id,
                source_directory=processed.validation.family.root,
                members=tuple(
                    (
                        str(member.relative_path),
                        worker._member_content_type(str(member.relative_path)),
                    )
                    for member in processed.validation.members
                ),
            )
        phase_seconds["processing_claim"] = time.perf_counter() - processing_start
        validation_start = time.perf_counter()
        with measured("durable_validation_with_materialization"):
            async with storage.open_protected_object(
                storage_locator=ingested.storage_locator,
                expected_storage_version=ingested.storage_version,
                expected_sha256=ingested.sha256,
                expected_byte_count=ingested.byte_count,
            ) as local:
                source_probe = await runner.probe(
                    local, include_timestamp_evidence=False
                )
            async with storage.open_protected_hls_family(
                media_id=media_id, attempt_id=attempt_id
            ) as family_root:
                validated = await hls.validate_hls_vod_family(
                    family=hls.HlsAttemptFamily(
                        family_root,
                        family_root / "index.m3u8",
                        family_root / "segment_%05d.ts",
                    ),
                    source_probe=source_probe,
                    accepted_source_duration_seconds=float(duration),
                    runner=runner,
                    ffmpeg_executable=ffmpeg_path,
                    timeout_seconds=float(
                        settings.recording_media_processing_timeout_seconds
                    ),
                )
        phase_seconds["validation_claim"] = time.perf_counter() - validation_start
        delivery_start = time.perf_counter()
        with measured("delivery_readiness_with_source_recheck"):
            async with storage.open_protected_object(
                storage_locator=ingested.storage_locator,
                expected_storage_version=ingested.storage_version,
                expected_sha256=ingested.sha256,
                expected_byte_count=ingested.byte_count,
            ):
                pass
            members, private = [], {}
            for item in stored:
                reference = str(uuid4())
                entry = item.logical_name == "index.m3u8"
                member = {
                    "member_reference": reference,
                    "member_kind": "entry_manifest" if entry else "segment",
                    "logical_uri": None if entry else item.logical_name,
                    "content_type": item.content_type,
                    "byte_count": item.byte_count,
                    "sha256": item.sha256,
                }
                members.append(member)
                private[reference] = {
                    **member,
                    "media_id": media_id,
                    "processing_attempt_id": attempt_id,
                    "output_family_id": family_id,
                    "is_current": True,
                    "storage_locator": item.storage_locator,
                    "storage_version": item.storage_version,
                    "logical_name": item.logical_name,
                }
            family = {
                "media_id": media_id,
                "processing_attempt_id": attempt_id,
                "output_family_id": family_id,
                "lifecycle_state": "validating",
                "is_current": True,
                "entry_member_reference": next(
                    m["member_reference"]
                    for m in members
                    if m["member_kind"] == "entry_manifest"
                ),
                "members": tuple(members),
                "policy_version": "recording_media_operational_policy_v1",
                "playback_profile": "recording_replay_hls_v1",
            }
            await worker._prove_delivery_readiness(
                media_id=media_id,
                attempt_id=attempt_id,
                output_family_id=family_id,
                repository=Repository(family, private),
                connection_pool=FakePool(),
                storage=storage,
            )
        phase_seconds["delivery_claim"] = time.perf_counter() - delivery_start
        total = time.perf_counter() - chain_start
        assert len([t for t in timings if t["stage"] == "source_probe"]) == 3
        assert len([t for t in timings if t["stage"] == "output_probe"]) == 4
        assert len([t for t in timings if t["stage"] == "terminal_decode"]) == 2
        assert validated.duration_coherent and validated.timeline_coherent
        report = {
            "act": "LIVEPLAN01_2026_09_12",
            "duration_seconds": duration,
            "source_byte_count": source_size,
            "machine": platform.machine(),
            "system": platform.system(),
            "ffmpeg_version": ffmpeg_pin.expected_version,
            "ffprobe_version": ffprobe_pin.expected_version,
            "tool_configuration_sha256": ffmpeg_pin.expected_configuration_sha256,
            "timings": timings,
            "phase_seconds": phase_seconds,
            "chain_seconds": total,
            "processing_timeout_seconds": settings.recording_media_processing_timeout_seconds,
            "stale_lock_seconds": settings.recording_media_stale_lock_seconds,
            "frame_probe_budget_seconds": media_tools._frame_probe_timeout_seconds(
                float(duration)
            ),
            "output_member_count": len(stored),
            "cleanup_complete": False,
            "limitations": 'Local synthetic video and audio with disk-backed storage and an in-memory repository. Excludes database, network, S3 and production latency.',
        }
    report["cleanup_complete"] = True
    destination = Path(os.environ.get("AVELI_BENCHMARK_OUTPUT", "build/benchmarks"))
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"probe_chain_{duration}s.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f'TOTAL {total:.3f} s. Temporary media removed.', flush=True)
