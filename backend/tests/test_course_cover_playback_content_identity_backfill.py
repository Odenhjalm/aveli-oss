"""Optional checks for a locally supplied course cover backfill implementation.

Place a trusted, import-safe implementation in backend/local_integrations/
course_cover_backfill.py and set AVELI_TEST_COURSE_COVER_BACKFILL=1 for this
pytest process. Use the asyncio backend with the AnyIO plugin. Run offline
with synthetic data and no live credentials. Tests use in-memory adapters.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture(scope="module", autouse=True)
def _load_backfill():
    """Defer loading the implementation until this test module runs."""
    global backfill
    if os.environ.get("AVELI_TEST_COURSE_COVER_BACKFILL") != "1":
        pytest.skip("Optional course cover checks require AVELI_TEST_COURSE_COVER_BACKFILL=1")

    target = Path(__file__).resolve().parents[1] / "local_integrations" / "course_cover_backfill.py"
    if not target.is_file() or target.resolve() != target:
        pytest.fail("Provide a regular backend/local_integrations/course_cover_backfill.py file")
    spec = importlib.util.spec_from_file_location("aveli_local_course_cover_backfill", target)
    if spec is None or spec.loader is None:
        pytest.fail("Cannot load the local course cover backfill")
    backfill = importlib.util.module_from_spec(spec)
    previous = sys.modules.get(spec.name)
    sys.modules[spec.name] = backfill
    try:
        spec.loader.exec_module(backfill)
        yield
    finally:
        if previous is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = previous


pytestmark = pytest.mark.anyio("asyncio")


MEDIA_ID = "00000000-0000-0000-0000-000000000001"


def _row(
    *,
    media_id: str = MEDIA_ID,
    media_type: str = "image",
    purpose: str = "course_cover",
    state: str = "ready",
    playback_object_path: str | None = "media/cover.jpg",
    file_size: int | None = None,
    content_hash: str | None = None,
    content_hash_algorithm: str | None = None,
    content_identity_computed_at=None,
):
    return {
        "id": media_id,
        "media_type": media_type,
        "purpose": purpose,
        "state": state,
        "playback_object_path": playback_object_path,
        "file_size": file_size,
        "content_hash": content_hash,
        "content_hash_algorithm": content_hash_algorithm,
        "content_identity_computed_at": content_identity_computed_at,
    }


def _downloader(payloads: dict[str, bytes]):
    async def download(path: str):
        payload = payloads[path]
        return backfill.IdentityResult(
            file_size=len(payload),
            content_hash=sha256(payload).hexdigest(),
        )

    return download


def _fixed_now() -> datetime:
    return datetime(2026, 5, 28, 12, 0, tzinfo=timezone.utc)


async def test_dry_run_computes_playback_hash_without_writes() -> None:
    updates = []

    def update(*args, **kwargs):  # pragma: no cover - must not be called
        updates.append((args, kwargs))
        return True

    results = await backfill.process_candidate_rows(
        [_row()],
        dry_run=True,
        download_identity=_downloader({"media/cover.jpg": b"playback-jpeg"}),
        update_identity=update,
        now_fn=_fixed_now,
    )

    expected_hash = sha256(b"playback-jpeg").hexdigest()
    assert updates == []
    assert results[0].status == "computed"
    assert results[0].byte_count == len(b"playback-jpeg")
    assert results[0].content_hash_prefix == expected_hash[:16]


async def test_apply_writes_only_ready_image_course_cover_assets() -> None:
    updates = []

    def update(media_asset_id, identity, computed_at):
        updates.append((media_asset_id, identity, computed_at))
        return True

    rows = [
        _row(media_id=MEDIA_ID, playback_object_path="media/cover.jpg"),
        _row(
            media_id="00000000-0000-0000-0000-000000000002",
            purpose="lesson_media",
            playback_object_path="media/lesson.jpg",
        ),
        _row(
            media_id="00000000-0000-0000-0000-000000000003",
            state="processing",
            playback_object_path="media/processing.jpg",
        ),
    ]

    results = await backfill.process_candidate_rows(
        rows,
        dry_run=False,
        download_identity=_downloader({"media/cover.jpg": b"playback-jpeg"}),
        update_identity=update,
        now_fn=_fixed_now,
    )

    assert [result.status for result in results] == ["updated", "refused", "refused"]
    assert [result.reason for result in results] == [
        None,
        "purpose_not_course_cover",
        "state_not_ready",
    ]
    assert [update[0] for update in updates] == [MEDIA_ID]


async def test_converted_original_png_playback_jpeg_hashes_playback_bytes() -> None:
    original_png = b"original-png-bytes"
    playback_jpeg = b"converted-jpeg-playback-bytes"
    assert sha256(original_png).hexdigest() != sha256(playback_jpeg).hexdigest()

    results = await backfill.process_candidate_rows(
        [_row(playback_object_path="media/converted-cover.jpg")],
        dry_run=True,
        download_identity=_downloader({"media/converted-cover.jpg": playback_jpeg}),
        now_fn=_fixed_now,
    )

    assert results[0].status == "computed"
    assert results[0].content_hash_prefix == sha256(playback_jpeg).hexdigest()[:16]
    assert results[0].content_hash_prefix != sha256(original_png).hexdigest()[:16]


async def test_missing_playback_path_is_refused() -> None:
    results = await backfill.process_candidate_rows(
        [_row(playback_object_path="")],
        dry_run=True,
        download_identity=_downloader({}),
        now_fn=_fixed_now,
    )

    assert results[0].status == "refused"
    assert results[0].reason == "playback_object_path_missing"


async def test_non_course_cover_explicit_asset_is_refused() -> None:
    results = await backfill.process_candidate_rows(
        [_row(purpose="profile_media")],
        dry_run=True,
        download_identity=_downloader({}),
        now_fn=_fixed_now,
    )

    assert results[0].status == "refused"
    assert results[0].reason == "purpose_not_course_cover"


def test_broad_media_backfill_arguments_are_not_supported() -> None:
    with pytest.raises(SystemExit):
        backfill.parse_args(["--dry-run", "--purpose", "lesson_media"])


def test_apply_requires_confirmation() -> None:
    args = backfill.parse_args(["--apply"])

    with pytest.raises(backfill.CourseCoverPlaybackIdentityError) as exc_info:
        backfill.validate_run_configuration(args)

    assert "--apply requires --confirm" in str(exc_info.value)


def test_non_local_apply_requires_production_confirmation() -> None:
    args = backfill.parse_args(
        [
            "--apply",
            "--confirm",
            backfill.CONFIRM_TOKEN,
            "--database-url",
            "postgresql://user:password@sample-75d2ac.example.invalid:5432/postgres",
        ]
    )

    with pytest.raises(backfill.CourseCoverPlaybackIdentityError) as exc_info:
        backfill.validate_run_configuration(args)

    assert "--allow-non-local-apply" in str(exc_info.value)


async def test_existing_mismatched_hash_is_refused_not_overwritten() -> None:
    updates = []
    stale_hash = sha256(b"original-png").hexdigest()

    def update(media_asset_id, identity, computed_at):  # pragma: no cover
        updates.append((media_asset_id, identity, computed_at))
        return True

    results = await backfill.process_candidate_rows(
        [_row(content_hash=stale_hash, content_hash_algorithm="sha256")],
        dry_run=False,
        download_identity=_downloader({"media/cover.jpg": b"playback-jpeg"}),
        update_identity=update,
        now_fn=_fixed_now,
    )

    assert updates == []
    assert results[0].status == "refused"
    assert results[0].reason == "hash_mismatch_refused"
    assert results[0].existing_hash_prefix == stale_hash[:16]
