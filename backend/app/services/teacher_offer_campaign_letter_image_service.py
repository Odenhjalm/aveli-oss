
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping
from uuid import UUID

import httpx

from ..config import settings
from ..utils import media_paths
from . import storage_service

logger = logging.getLogger(__name__)

LETTER_CROP_FOLDER = "special-offer-letter-images"
#: Bump on ANY change of geometry or encoding: a new revision is a new path,
#: so letters already sent keep the object they point at.
LETTER_CROP_REVISION = "r1"
#: compositor_version -> (width, height, crop_top). The keys must cover
#: `special_offer_output_versioning.CAMPAIGN_REQUIRED_OUTPUT_SPEC`; a future
#: compositor version falls back to the key art until it is added here.
#: 912 is the top edge of the compositor's fact strip box (96, 912, 1504, 990)
#: in `special_offer_hybrid_composite_service._draw_education_commercial_facts`.
_CROPPABLE_OUTPUTS: dict[str, tuple[int, int, int]] = {
    "landscape_luxury_hybrid_v1": (1600, 1000, 912),
}
#: The compositor's own encoding (`special_offer_hybrid_composite_service`,
#: `compose_special_offer_hybrid_image_bytes`). 4:4:4 at an 8-pixel row
#: boundary, so the cut has no chroma bleed from the strip.
_JPEG_SAVE: dict[str, Any] = dict(
    format="JPEG", quality=94, subsampling=0, progressive=False, optimize=False
)
#: Send path and previews: total time, lock wait included. The delivery path
#: waits with its transaction open, so this must stay well below
#: `db.RUNTIME_DB_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS` (15 s); a test pins
#: it at no more than half of it.
SEND_BUDGET_SECONDS = 6.0
PREWARM_BUDGET_SECONDS = 60.0
#: A failure that will repeat (storage not configured, upload refused and the
#: object absent, an invalid object at the path, a composite that cannot be
#: cropped): no new attempt before this.
FAILURE_RETRY_SECONDS = 300.0
#: A failure that may not repeat (network error, 5xx, 429, the time budget,
#: our own upload not yet visible): tried again after this, so a worker
#: restart plus one blip during a send costs about ten letters the crop, not
#: a whole occurrence. Shorter than `PREWARM_INTERVAL_SECONDS`, so every
#: pre-warm tick retries it.
TRANSIENT_RETRY_SECONDS = 20.0
_HTTP_TIMEOUT = httpx.Timeout(8.0, connect=3.0)
_MIN_BYTES, _MAX_BYTES = 10_000, 8 * 1024 * 1024
PREWARM_HORIZON = timedelta(hours=48)
PREWARM_INTERVAL_SECONDS = 30.0
_CACHE_LIMIT = 256
#: After our own upload the first public GET can, in principle, race the
#: object becoming visible. One short second look, inside the budget.
_VERIFY_ATTEMPTS = 2
_VERIFY_RETRY_SECONDS = 1.0
_STATE_HASH = re.compile(r"^[0-9a-f]{64}$")
_HTTP_REASON = re.compile(r"_http_(\d{3})$")
#: HTTP answers that say "try again later", not "this will never work".
_TRANSIENT_STATUSES = frozenset({408, 425, 429})


@dataclass(frozen=True, slots=True)
class LetterCropSpec:
    special_offer_id: str
    composite_media_asset_id: str
    composite_state_hash: str
    #: `composite_playback_object_path`, in `public-media`.
    composite_object_path: str
    crop_object_path: str
    crop_top: int
    width: int = 1600
    height: int = 1000


@dataclass(frozen=True, slots=True)
class _CropState:
    url: str | None
    retry_at: float


_STATE: dict[str, _CropState] = {}
_LOCKS: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}


def _reset_cache() -> None:
    """For tests: pytest-anyio gives every test a new event loop."""
    _STATE.clear()
    _LOCKS.clear()


def _exact_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def crop_object_path(
    *, special_offer_id: str, composite_state_hash: str, composite_media_asset_id: str, crop_top: int
) -> str:
    """The deterministic crop path, validated like every new upload path.

    `validate_new_upload_object_path` admits `media/derived/` and puts local
    runs under their `dev/<namespace>/` prefix, so a test can never write a
    production path.
    """
    raw = (
        Path("media")
        / "derived"
        / LETTER_CROP_FOLDER
        / special_offer_id
        / composite_state_hash
        / composite_media_asset_id
        / f"top-{int(crop_top)}-{LETTER_CROP_REVISION}.jpg"
    ).as_posix()
    return media_paths.validate_new_upload_object_path(raw)


def crop_spec_for(row: Mapping[str, Any]) -> LetterCropSpec | None:
    """The crop this letter row would use, or `None`. Never raises.

    `None` unless the composite is a known croppable output with exactly its
    table geometry, its id is a UUID, its state hash is 64 lowercase hex, and
    its playback path ends in `/{media_asset_id}.jpg`, which binds the bytes
    at that path to the id the crop path is keyed on.
    """
    try:
        geometry = _CROPPABLE_OUTPUTS.get(str(row.get("composite_compositor_version") or "").strip())
        if geometry is None:
            return None
        width, height, crop_top = geometry
        if _exact_int(row.get("composite_output_width")) != width:
            return None
        if _exact_int(row.get("composite_output_height")) != height:
            return None
        raw_media_id = str(row.get("composite_media_asset_id") or "").strip()
        media_asset_id = str(UUID(raw_media_id))
        if media_asset_id != raw_media_id:
            # Only the canonical lowercase form the database's `::text` gives.
            return None
        state_hash = str(row.get("composite_state_hash") or "").strip()
        if not _STATE_HASH.fullmatch(state_hash):
            return None
        special_offer_id = str(UUID(str(row.get("special_offer_id") or "").strip()))
        composite_path = str(row.get("composite_playback_object_path") or "").strip()
        if not composite_path or not composite_path.endswith(f"/{media_asset_id}.jpg"):
            return None
        return LetterCropSpec(
            special_offer_id=special_offer_id,
            composite_media_asset_id=media_asset_id,
            composite_state_hash=state_hash,
            composite_object_path=composite_path,
            crop_object_path=crop_object_path(
                special_offer_id=special_offer_id,
                composite_state_hash=state_hash,
                composite_media_asset_id=media_asset_id,
                crop_top=crop_top,
            ),
            crop_top=crop_top,
            width=width,
            height=height,
        )
    except Exception:
        return None


def crop_composite_top(
    composite_jpeg: bytes, *, crop_top: int = 912, size: tuple[int, int] = (1600, 1000)
) -> bytes:
    """The top `crop_top` rows of a composite, re-encoded like the compositor.

    Synchronous and CPU-bound: callers run it through `asyncio.to_thread`.
    Refuses (`ValueError`) anything but an RGB JPEG of exactly `size`.
    The output is deterministic for the same input and Pillow build.
    """
    from PIL import Image

    width, height = size
    if not 0 < int(crop_top) < height:
        raise ValueError("crop_top outside the composite")
    try:
        image = Image.open(BytesIO(composite_jpeg))
    except Exception as exc:
        raise ValueError("composite is not a readable image") from exc
    try:
        try:
            image.load()
        except Exception as exc:
            raise ValueError("composite is not a readable image") from exc
        if image.format != "JPEG" or image.mode != "RGB" or image.size != (width, height):
            raise ValueError(
                f"composite must be an RGB JPEG of {width}x{height}, "
                f"got {image.format} {image.mode} {image.size}"
            )
        cropped = image.crop((0, 0, width, int(crop_top)))
        try:
            output = BytesIO()
            cropped.save(output, **_JPEG_SAVE)
            return output.getvalue()
        finally:
            cropped.close()
    finally:
        image.close()


def _verify(body: bytes, *, size: tuple[int, int], expected_sha: str | None = None) -> bool:
    """Whether `body` is a usable crop: bounded size, RGB JPEG of `size`.

    With `expected_sha` the bytes must also be exactly the ones we uploaded.
    The caller checks the content type.
    """
    if not isinstance(body, (bytes, bytearray)) or not _MIN_BYTES <= len(body) <= _MAX_BYTES:
        return False
    if expected_sha is not None and hashlib.sha256(body).hexdigest() != expected_sha:
        return False
    try:
        from PIL import Image

        with Image.open(BytesIO(bytes(body))) as image:
            image.load()
            return image.format == "JPEG" and image.mode == "RGB" and image.size == tuple(size)
    except Exception:
        return False


def _is_jpeg(content_type: str) -> bool:
    return str(content_type or "").strip().lower().startswith("image/jpeg")


async def _fetch(url: str) -> tuple[int, str, bytes]:
    """GET one public URL: (status, content type, body). The only HTTP here.

    No redirects are followed, and a body longer than `_MAX_BYTES` is cut at
    `_MAX_BYTES + 1`, which every caller then refuses. Tests and the evidence
    harness replace this function.
    """
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT, follow_redirects=False) as client:
        async with client.stream("GET", url) as response:
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                chunks.append(chunk)
                total += len(chunk)
                if total > _MAX_BYTES:
                    break
            return response.status_code, str(response.headers.get("content-type") or ""), b"".join(chunks)


def verified_crop_url(spec: LetterCropSpec | None) -> str | None:
    """The crop URL if this process has verified it, else `None`. Never raises.

    A pure dictionary lookup: no IO, safe inside any transaction.
    """
    try:
        if spec is None:
            return None
        state = _STATE.get(spec.crop_object_path)
        return state.url if state is not None and state.url else None
    except Exception:
        return None


def _remember(path: str, state: _CropState) -> None:
    if path not in _STATE and len(_STATE) >= _CACHE_LIMIT:
        _STATE.pop(next(iter(_STATE)))
    _STATE[path] = state


def _ready(spec: LetterCropSpec, url: str, *, created: bool, size_bytes: int) -> str:
    _remember(spec.crop_object_path, _CropState(url=url, retry_at=0.0))
    logger.info(
        "campaign_letter_image_ready",
        extra={"campaign_letter_image": {"created": created, "bytes": size_bytes}},
    )
    return url


def _is_transient(reason: str) -> bool:
    if reason == "budget_exceeded" or reason.endswith("_network_error"):
        return True
    match = _HTTP_REASON.search(reason)
    if match is None:
        return False
    status = int(match.group(1))
    if status >= 500 or status in _TRANSIENT_STATUSES:
        return True
    return reason.startswith("verify_http_") and status in (400, 404)


def _fail(spec: LetterCropSpec, reason: str) -> None:
    """Record a fallback. Never replaces a verified crop."""
    existing = _STATE.get(spec.crop_object_path)
    if existing is not None and existing.url:
        return None
    transient = _is_transient(reason)
    window = TRANSIENT_RETRY_SECONDS if transient else FAILURE_RETRY_SECONDS
    _remember(spec.crop_object_path, _CropState(url=None, retry_at=time.monotonic() + window))
    logger.warning(
        "campaign_letter_image_fallback",
        extra={
            "campaign_letter_image": {
                "reason": reason,
                "transient": transient,
                "retry_after_seconds": window,
            }
        },
    )
    return None


def _lock_for(path: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    entry = _LOCKS.get(path)
    if entry is None or entry[0] is not loop:
        if len(_LOCKS) >= _CACHE_LIMIT:
            for key in [k for k, (_, lock) in _LOCKS.items() if not lock.locked()]:
                _LOCKS.pop(key, None)
        entry = (loop, asyncio.Lock())
        _LOCKS[path] = entry
    return entry[1]


async def _verify_public(url: str, *, size: tuple[int, int], expected_sha: str | None) -> tuple[bool, str]:
    reason = "verify_failed"
    for attempt in range(_VERIFY_ATTEMPTS):
        try:
            status, content_type, body = await _fetch(url)
        except Exception:
            return False, "verify_network_error"
        if status == 200:
            if not _is_jpeg(content_type):
                return False, "verify_not_jpeg"
            if await asyncio.to_thread(_verify, body, size=size, expected_sha=expected_sha):
                return True, "ok"
            return False, "verify_content_mismatch"
        reason = f"verify_http_{status}"
        if status not in (400, 404) or attempt + 1 >= _VERIFY_ATTEMPTS:
            break
        await asyncio.sleep(_VERIFY_RETRY_SECONDS)
    return False, reason


async def _attempt(spec: LetterCropSpec) -> str | None:
    """One locked attempt: find or make the crop, then verify it publicly."""
    size = (spec.width, spec.crop_top)
    try:
        storage = storage_service.get_storage_service(settings.media_public_bucket)
        if not bool(getattr(storage, "enabled", False)):
            return _fail(spec, "storage_not_configured")
        crop_url = str(storage.public_url(spec.crop_object_path) or "").strip()
        composite_url = str(storage.public_url(spec.composite_object_path) or "").strip()
        if not crop_url or not composite_url:
            return _fail(spec, "storage_not_configured")
    except storage_service.StorageServiceError:
        return _fail(spec, "storage_not_configured")
    except Exception:
        logger.error("campaign letter crop: storage lookup failed")
        return _fail(spec, "storage_lookup_error")

    # 1. Already there (made by another process, or by us before a restart)?
    try:
        status, content_type, body = await _fetch(crop_url)
    except Exception:
        return _fail(spec, "crop_lookup_network_error")
    if status == 200:
        if _is_jpeg(content_type) and await asyncio.to_thread(_verify, body, size=size):
            return _ready(spec, crop_url, created=False, size_bytes=len(body))
        return _fail(spec, "existing_object_invalid")
    if status not in (400, 404):
        # Storage answers but not with "missing": do not upload into that.
        return _fail(spec, f"crop_lookup_http_{status}")

    # 2. Make it from the composite's public bytes.
    try:
        status, _content_type, composite = await _fetch(composite_url)
    except Exception:
        return _fail(spec, "composite_network_error")
    if status != 200:
        return _fail(spec, f"composite_http_{status}")
    if not _MIN_BYTES <= len(composite) <= _MAX_BYTES:
        return _fail(spec, "composite_size_out_of_bounds")
    try:
        crop = await asyncio.to_thread(
            crop_composite_top, composite, crop_top=spec.crop_top, size=(spec.width, spec.height)
        )
    except Exception:
        return _fail(spec, "crop_failed")
    crop_sha = hashlib.sha256(crop).hexdigest()

    # 3. Upload without overwrite. A duplicate (lost race with another
    #    process, or a retry after a timeout) is not an error: the re-verify
    #    below accepts any valid crop at the path.
    uploaded = False
    try:
        await storage.upload_object(
            spec.crop_object_path,
            content=crop,
            content_type="image/jpeg",
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
        uploaded = True
    except Exception:
        logger.info("campaign_letter_image_upload_unconfirmed")

    # 4. Verify the exact public URL that goes into letters.
    ok, reason = await _verify_public(crop_url, size=size, expected_sha=crop_sha if uploaded else None)
    if ok:
        return _ready(spec, crop_url, created=uploaded, size_bytes=len(crop))
    return _fail(spec, reason if uploaded else f"upload_failed_and_{reason}")


async def ensure_letter_crop(spec: LetterCropSpec | None, *, budget_seconds: float) -> str | None:
    """The verified crop URL, making the crop if needed; else `None`.

    Never raises except `asyncio.CancelledError`. The whole call, including
    the wait for another caller's attempt, is bounded by `budget_seconds`.
    Makes no database call, so it cannot abort the caller's transaction.
    """
    if spec is None:
        return None
    path = spec.crop_object_path
    started = {"attempt": False}

    async def locked() -> str | None:
        async with _lock_for(path):
            state = _STATE.get(path)
            if state is not None:
                if state.url:
                    return state.url
                if time.monotonic() < state.retry_at:
                    return None
            started["attempt"] = True
            return await _attempt(spec)

    try:
        state = _STATE.get(path)
        if state is not None:
            if state.url:
                return state.url
            if time.monotonic() < state.retry_at:
                return None
        return await asyncio.wait_for(locked(), timeout=max(0.001, float(budget_seconds)))
    except asyncio.CancelledError:
        raise
    except asyncio.TimeoutError:
        # The attempt may have verified the crop just before the budget ran
        # out (`wait_for` can discard a finished result): keep that success.
        if verified_crop_url(spec):
            return verified_crop_url(spec)
        if started["attempt"]:
            # Our own attempt ran out of time: back off like any transient failure.
            return _fail(spec, "budget_exceeded")
        # Still waiting for someone else's attempt: leave the cache to it.
        return None
    except Exception:
        logger.error("campaign letter crop: unexpected error")
        try:
            if verified_crop_url(spec):
                return verified_crop_url(spec)
            return _fail(spec, "unexpected_error")
        except Exception:
            return None


#: The pre-warm candidates: education-package campaigns whose next letter is
#: due within the horizon or still sending. Read-only, outside every send
#: transaction. The module's only SQL statement.
_PREWARM_CANDIDATES_SQL = """
select c.id::text as campaign_id
  from app.teacher_offer_campaigns as c
  join app.special_offers as o on o.id = c.special_offer_id
 where c.lifecycle_status = 'sending'
   and o.terms_version = 'education_package_v3'
   and ((c.content_source_kind = 'occurrence' and exists (
          select 1 from app.teacher_offer_campaign_occurrences as occ
           where occ.campaign_id = c.id and occ.draft_removed_at is null
             and ((occ.lifecycle_status = 'planned' and occ.due_at <= %(horizon)s)
               or (occ.lifecycle_status = 'materialized' and occ.send_until_at > %(now)s))))
     or (coalesce(c.content_source_kind, 'legacy') <> 'occurrence'
         and c.starts_at <= %(horizon)s and c.ends_at > %(now)s))
 order by c.id
 limit 20
"""


async def prewarm_due_letter_images(*, now: datetime | None = None) -> int:
    """Make and verify the crops letters due soon will use. Returns how many are ready.

    Runs from the recurrence worker in its own task, so slow storage never
    delays materialization. One short connection reads the candidates and
    their letter rows, is rolled back and released, and only then does any
    network call start. Never raises except `asyncio.CancelledError`.
    """
    from psycopg.rows import dict_row

    from .. import db
    from . import teacher_offer_campaign_email_service as mail

    moment = now or datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    try:
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            try:
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        _PREWARM_CANDIDATES_SQL, {"now": moment, "horizon": moment + PREWARM_HORIZON}
                    )
                    campaign_ids = [str(dict(item)["campaign_id"]) for item in await cur.fetchall()]
                    for campaign_id in campaign_ids:
                        row = await mail._load_campaign_row(cur, campaign_id)
                        if row:
                            rows.append(row)
            finally:
                await conn.rollback()
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.error("campaign_letter_image_prewarm_select_failed")
        return 0

    ready = 0
    for row in rows:
        try:
            if mail.letter_image_kind(row) != "composite_top":
                continue
            if await ensure_letter_crop(crop_spec_for(row), budget_seconds=PREWARM_BUDGET_SECONDS):
                ready += 1
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error("campaign_letter_image_prewarm_failed")
    return ready


__all__ = [
    "FAILURE_RETRY_SECONDS",
    "LETTER_CROP_FOLDER",
    "LETTER_CROP_REVISION",
    "LetterCropSpec",
    "PREWARM_BUDGET_SECONDS",
    "PREWARM_HORIZON",
    "PREWARM_INTERVAL_SECONDS",
    "SEND_BUDGET_SECONDS",
    "TRANSIENT_RETRY_SECONDS",
    "crop_composite_top",
    "crop_object_path",
    "crop_spec_for",
    "ensure_letter_crop",
    "prewarm_due_letter_images",
    "verified_crop_url",
]
