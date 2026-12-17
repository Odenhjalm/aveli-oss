"""Bounded RP4-I worker for canonical Recording-derived Media.

The worker transports evidence into Canonical Media Authority.  It never
establishes Media truth itself, mounts no delivery route, and keeps protected
source/storage/tool detail outside logs and product DTOs.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
import errno
import hashlib
import logging
from pathlib import Path
import shutil
import time
from typing import Any, AsyncIterator, Awaitable, Callable, Coroutine, Mapping, TypeVar
from uuid import uuid4

import psycopg

from ..config import settings
from ..db import pool
from . import gathering_recording_media_service as media_authority
from .gathering_recording_media_delivery import (
    RecordingMediaDeliveryFailure,
    RecordingMediaDeliveryRequest,
    RecordingMediaDeliveryService,
)
from .gathering_recording_media_delivery_adapters import (
    InternalRecordingMediaReadinessAuthorizer,
    ProtectedLocalRecordingMediaDeliveryGateway,
    RepositoryRecordingMediaOutputFamilyResolver,
)
from .gathering_recording_media_observability import (
    RecordingMediaObservation,
    RecordingMediaObservabilityEmitter,
    RecordingMediaOutputCounts,
)
from .recording_object_store_retry import (
    AUTOMATIC_TRIES,
    RetryingRecordingObjectStore,
    StorageSilence,
    storage_waits_end_at,
    transient_retry_at,
)
from .recording_processors import heed_stop, processors, tell_to_stop
from .recording_source_object_storage import (
    RecordingSourceObjectStorageClient,
    RecordingSourceS3Settings,
)
from .gathering_recording_media_source_resolver import (
    RecordingMediaSourceFailure,
    RecordingMediaSourceRegistration,
    RecordingMediaSourceResolver,
)
from .gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
    RecordingMediaStorageFailure,
    StoredRecordingMediaObject,
)
from .recording_media_hls import (
    HlsAttemptFamily,
    RecordingMediaHlsAttemptResult,
    RecordingMediaHlsFailure,
    process_recording_media_hls_attempt,
    select_processing_class,
    validate_hls_vod_family,
)
from .recording_media_tool_runner import (
    MediaToolIdentityPin,
    MediaToolLimits,
    PinnedRecordingMediaToolRunner,
    RecordingMediaToolFailure,
    VerifiedMediaToolchain,
)


logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 2
DEFAULT_POLL_INTERVAL_SECONDS = 5
MAX_BATCH_SIZE = 50
DATABASE_WAITS_SECONDS = (1.0, 3.0, 9.0, 27.0, 60.0, 60.0, 60.0, 60.0, 60.0)
# Kept free at the end of a claim, so that a storage failure can still be
# recorded as one before the claim expires.
CLAIM_CLOSING_SECONDS = 30.0
# The worker was told to stop, as every release does, and ended its work itself.
ORDERLY_STOP_REASON = "recording_media_worker_stopped"
_AMBIGUOUS_TOOL_REASONS = frozenset(
    {
        "media_tool_timeout",
        "media_tool_abort_unconfirmed",
        "media_tool_communication_failed",
        "media_tool_spawn_failed",
        "media_tool_executable_unavailable",
        "source_probe_failed",
        "output_probe_failed",
        "hls_processing_execution_failed",
        "full_terminal_decode_failed",
    }
)

_Result = TypeVar("_Result")

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_last_failure_reason: str | None = None
_last_processed_count = 0
_observability = RecordingMediaObservabilityEmitter(unsafe_field_policy="reject")
_storage_silence = StorageSilence("media")


class RecordingMediaWorkerError(RuntimeError):
    def __init__(
        self,
        reason_code: str,
        *,
        outcome: str = "reconciliation_required",
    ) -> None:
        normalized = _safe_reason(reason_code)
        super().__init__(normalized)
        self.reason_code = normalized
        self.outcome = outcome


@dataclass(frozen=True, slots=True, repr=False)
class RecordingMediaWorkerDecision:
    status: str
    reason_code: str
    media_id: str | None = None
    processing_attempt_id: str | None = None


@dataclass(frozen=True, slots=True)
class RecordingMediaWorkerRun:
    intake_processed: int = 0
    media_processed: int = 0
    postprocessing_processed: int = 0
    cleanup_processed: int = 0
    failed: int = 0
    reconciliation_required: int = 0


@dataclass(frozen=True, slots=True, repr=False)
class RecordingMediaRuntime:
    source_resolver: RecordingMediaSourceResolver
    storage: ProtectedRecordingMediaStorage
    tool_runner: PinnedRecordingMediaToolRunner
    work_root: Path


class _LeasedWork:
    """Keep what the work inside a lease raised.

    Closing a lease reads the stored object once more.  When that read fails
    too, Python reports only the read, and a tool that failed or never stopped
    would pass for a storage fault.
    """

    def __init__(self) -> None:
        self.failure: BaseException | None = None

    def __enter__(self) -> None:
        return None

    def __exit__(self, _type: Any, failure: BaseException | None, _trace: Any) -> None:
        self.failure = failure


@dataclass(frozen=True, slots=True, repr=False)
class RecordingMediaAcceptedIngest:
    evidence_id: str
    storage_locator: str
    storage_version: str
    sha256_digest: str
    byte_count: int
    accepted_source_duration_seconds: float


def _repository() -> Any:
    from ..repositories import gathering_recording_media

    return gathering_recording_media


def _runtime() -> RecordingMediaRuntime:
    pin = MediaToolIdentityPin(
        expected_version=settings.recording_media_expected_tool_version,
        expected_configuration_sha256=(
            settings.recording_media_expected_tool_configuration_sha256
        ),
    )
    runner = PinnedRecordingMediaToolRunner(
        ffmpeg_executable=settings.recording_media_ffmpeg_binary,
        ffprobe_executable=settings.recording_media_ffprobe_binary,
        ffmpeg_pin=pin,
        ffprobe_pin=pin,
        limits=MediaToolLimits(
            max_run_timeout_seconds=float(
                settings.recording_media_processing_timeout_seconds
            )
        ),
    )
    work_root = Path(settings.recording_media_work_root)
    return RecordingMediaRuntime(
        source_resolver=RecordingMediaSourceResolver(
            source_root=Path(settings.recording_media_source_root),
            wrap_client=RetryingRecordingObjectStore,
        ),
        storage=ProtectedRecordingMediaStorage(
            store=RecordingSourceObjectStorageClient(_media_object_storage_settings()),
            work_root=work_root,
            wrap_store=RetryingRecordingObjectStore,
        ),
        tool_runner=runner,
        work_root=work_root,
    )


def _media_object_storage_settings() -> RecordingSourceS3Settings:
    """Layer 2's container, on Layer 1's already-rolled-out transport.

    The endpoint, region and credentials are the same object-storage account;
    only the bucket differs, and it differs deliberately — Layer 1 is written by
    the provider's egress, Layer 2 by Aveli, and governed output does not share
    a container with material a third party can write.
    """

    return RecordingSourceS3Settings(
        endpoint_url=settings.recording_source_s3_endpoint_url,
        region=settings.recording_source_s3_region,
        bucket=settings.recording_media_s3_bucket,
        access_key_id=settings.recording_source_s3_access_key_id,
        secret_access_key=settings.recording_source_s3_secret_access_key,
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _required(value: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        candidate = str(value.get(key) or "").strip()
        if candidate:
            return candidate
    raise RecordingMediaWorkerError("recording_media_worker_lineage_missing")


def _safe_reason(value: Any) -> str:
    candidate = str(value or "").strip().lower()
    if (
        candidate
        and len(candidate) <= 128
        and all(character.isalnum() or character in "_.:-" for character in candidate)
    ):
        return candidate
    return "recording_media_worker_processing_error"


def _accepted_ingest(row: Mapping[str, Any]) -> RecordingMediaAcceptedIngest:
    digest = _required(row, "accepted_ingest_sha256_digest").lower()
    accepted_source_digest = _required(row, "accepted_source_sha256_digest").lower()
    try:
        byte_count = int(row.get("accepted_ingest_byte_count"))
        accepted_source_byte_count = int(row.get("accepted_source_byte_count"))
        duration_ms = int(row.get("accepted_source_duration_ms"))
    except (TypeError, ValueError) as exc:
        raise RecordingMediaWorkerError(
            "recording_media_accepted_ingest_evidence_invalid"
        ) from exc
    if (
        len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
        or digest != accepted_source_digest
        or byte_count < 1
        or byte_count != accepted_source_byte_count
        or duration_ms < 1
    ):
        raise RecordingMediaWorkerError(
            "recording_media_accepted_ingest_lineage_conflict"
        )
    return RecordingMediaAcceptedIngest(
        evidence_id=_required(row, "accepted_ingest_evidence_id"),
        storage_locator=_required(row, "accepted_ingest_storage_locator"),
        storage_version=_required(row, "accepted_ingest_storage_version"),
        sha256_digest=digest,
        byte_count=byte_count,
        accepted_source_duration_seconds=duration_ms / 1000.0,
    )


@asynccontextmanager
async def _claim_deadline(claim_started: float) -> AsyncIterator[asyncio.Timeout]:
    """Bound one claim, and let no wait for storage outlast it."""

    ends_at = claim_started + float(settings.recording_media_processing_timeout_seconds)
    remaining = ends_at - asyncio.get_running_loop().time()
    async with asyncio.timeout_at(ends_at) as deadline:
        with storage_waits_end_at(time.monotonic() + remaining - CLAIM_CLOSING_SECONDS):
            yield deadline


@asynccontextmanager
async def _open_accepted_ingest(
    *,
    row: Mapping[str, Any],
    storage: ProtectedRecordingMediaStorage,
) -> AsyncIterator[tuple[Path, RecordingMediaAcceptedIngest]]:
    ingest = _accepted_ingest(row)
    async with storage.open_protected_object(
        storage_locator=ingest.storage_locator,
        expected_storage_version=ingest.storage_version,
        expected_sha256=ingest.sha256_digest,
        expected_byte_count=ingest.byte_count,
    ) as source_path:
        yield source_path, ingest


def _exception_reason(exc: BaseException) -> str:
    return _safe_reason(getattr(exc, "reason_code", ""))


def _claim_failure(
    exc: BaseException, *, deadline: asyncio.Timeout, work: _LeasedWork
) -> tuple[str, str]:
    # Async context-manager cleanup may replace the injected CancelledError.
    # The expired claim remains ambiguous regardless of the cleanup exception.
    if deadline.expired():
        return "recording_media_claim_timeout", "reconciliation_required"
    if isinstance(exc, asyncio.CancelledError):
        # The tool runner kills its process and waits for it before it lets a stop
        # through, and gives what it could not see end as the cause.  Work that
        # had already failed when the stop came keeps the reason it failed for.
        first = exc.__cause__ or work.failure
        if first is None or isinstance(first, asyncio.CancelledError):
            return ORDERLY_STOP_REASON, "interrupted"
        return _failure_meaning(first)
    reason, outcome = _failure_meaning(exc)
    if outcome == "retryable" and work.failure is not None and work.failure is not exc:
        # Storage failed only while the lease closed.  The work had already
        # ended for another reason, and that reason decides.
        return _failure_meaning(work.failure)
    return reason, outcome


def _failure_meaning(exc: BaseException) -> tuple[str, str]:
    reason = _exception_reason(exc)
    if isinstance(
        exc,
        (
            RecordingMediaWorkerError,
            RecordingMediaSourceFailure,
            RecordingMediaStorageFailure,
            RecordingMediaDeliveryFailure,
        ),
    ):
        return reason, exc.outcome
    if isinstance(exc, (RecordingMediaHlsFailure, RecordingMediaToolFailure)):
        return reason, (
            "reconciliation_required" if reason in _AMBIGUOUS_TOOL_REASONS else "failed"
        )
    if isinstance(exc, OSError) and (code := errno.errorcode.get(exc.errno or 0)):
        # A full disk reads `enospc`, and not as a fault in the code.
        reason = f"recording_media_worker_{code.lower()}"
    return reason, "reconciliation_required"


def _fingerprint(*values: str) -> str:
    payload = "\x1f".join(values).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _correlation(*values: str) -> str:
    return f"corr_v1_{_fingerprint(*values)}"


def _emit(
    *,
    event_type: str,
    scope: str,
    result: str,
    correlation_values: tuple[str, ...] = (),
    **kwargs: Any,
) -> None:
    try:
        _observability.emit(
            RecordingMediaObservation(
                event_type=event_type,
                scope=scope,
                result=result,
                correlation_fingerprint=(
                    _correlation(*correlation_values) if correlation_values else None
                ),
                **kwargs,
            )
        )
    except Exception:
        # Observability is removable and cannot block or mutate Media truth.
        return


def _toolchain_version(toolchain: VerifiedMediaToolchain) -> str:
    digest = _fingerprint(
        toolchain.ffmpeg_version,
        toolchain.ffprobe_version,
        toolchain.ffmpeg_configuration_sha256,
        toolchain.ffprobe_configuration_sha256,
    )
    return f"recording_media_toolchain_v1:{digest}"


async def _cleanup_attempt_workspace(
    *, work_root: Path, family_root: Path | None
) -> None:

    if family_root is None:
        return

    def remove() -> None:
        try:
            root = work_root.expanduser().resolve(strict=True)
            target = family_root.resolve(strict=False)
            target.relative_to(root / "recording_media_hls")
            if target.is_symlink():
                return
            shutil.rmtree(target, ignore_errors=True)
        except (OSError, ValueError):
            return

    await asyncio.to_thread(remove)


def _remove_abandoned_files(work_root: Path, *, older_than_seconds: float) -> int:
    """Remove what a worker that died left on the volume, gigabytes a lesson.

    A worker that is stopped in order cleans up after itself.  One that is killed
    cannot, and nothing else ever looks here.  No claim lives as long as the
    stale limit, so nothing older can belong to work that is still going on.
    """

    oldest = time.time() - older_than_seconds
    removed = 0
    try:
        root = work_root.expanduser().resolve(strict=True)
    except OSError:
        return 0
    for pattern in ("recording_media_leases/*", "recording_media_hls/*/*"):
        for path in root.glob(pattern):
            try:
                if path.stat().st_mtime > oldest:
                    continue
                # A link on the way would lead out of the volume.
                path.resolve(strict=True).relative_to(root)
                shutil.rmtree(path)
            except (OSError, ValueError):
                continue
            removed += 1
    return removed


@dataclass(slots=True)
class _Claim:
    """The work this worker holds.  Empty until the claim is being committed.

    Filled before the commit and not after it: a stop or a lost connection may
    land on the commit itself, and then only the claim token can tell whether the
    claim was made.  Whoever finds it filled gives the work back.
    """

    row: dict[str, Any] = field(default_factory=dict)
    runtime: RecordingMediaRuntime | None = None


async def _claim_work(
    claim: _Claim,
    take: Callable[..., Awaitable[Any]],
    *,
    runtime: RecordingMediaRuntime | None,
    connection_pool: Any,
    nothing_waits: str,
) -> str | None:
    """Claim the next work, or answer why there is none to do now."""

    heed_stop()
    async with connection_pool.connection() as conn:
        claimed = await take(conn=conn)
        if claimed is None:
            await conn.commit()
            return nothing_waits
        active_runtime = runtime or _runtime()
        if not await _storage_answers(active_runtime.storage):
            # Undone before it was committed: the try is unspent.
            await conn.rollback()
            return "recording_media_storage_unavailable"
        claim.runtime = active_runtime
        claim.row = dict(_mapping(claimed))
        await conn.commit()
    heed_stop()
    return None


def _unstarted_because(exc: BaseException) -> str:
    if isinstance(exc, asyncio.CancelledError):
        return ORDERLY_STOP_REASON
    return "recording_media_claim_unanswered"


async def _finish(step: Coroutine[Any, Any, _Result]) -> _Result:
    """Let an outcome be written, also when the worker is told to stop meanwhile.

    The stop is passed on as soon as it is settled whether it was written.
    """

    task = asyncio.create_task(step)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()
        raise


async def process_next_intake(
    *,
    repository: Any | None = None,
    authority: Any = media_authority,
    connection_pool: Any = pool,
) -> RecordingMediaWorkerDecision:
    repo = repository or _repository()
    async with connection_pool.connection() as conn:
        claimed = await repo.claim_next_promotion_intake(conn=conn)
        await conn.commit()
    if claimed is None:
        return RecordingMediaWorkerDecision("idle", "recording_media_intake_idle")
    row = _mapping(claimed)
    if row.get("intake_result") == "reconciliation_required":
        _report_stop(
            correlation=(str(row["promotion_request_id"]),),
            status="reconciliation_required",
            failure_stage="intake",
            reason_code=str(row.get("last_reason_code") or ""),
        )
        return RecordingMediaWorkerDecision(
            "reconciliation_required",
            "recording_media_intake_reconciliation_required",
        )
    promotion_request_id = _required(row, "promotion_request_id")
    claim_token = _required(row, "claim_token")
    try:
        result = await _authority_result(
            lambda conn: authority.accept_claimed_intake(
                promotion_request_id=promotion_request_id,
                claim_token=claim_token,
                max_attempts=settings.recording_media_max_attempts,
                repository=repo,
                conn=conn,
            ),
            connection_pool=connection_pool,
        )
    except Exception as exc:
        reason = _exception_reason(exc)
        if _database_is_away(exc):
            # One transaction accepts a lesson, whole or not at all.  If it did not
            # land, recovery takes the claim back and the evaluation resumes
            # under the same intake.  If it did, the lesson is already on its way.
            logger.error(
                "CANONICAL_RECORDING_MEDIA_INTAKE_INTERRUPTED",
                extra={
                    "recording_media_worker": {
                        "cause": type(exc).__name__,
                        "correlation": _correlation(promotion_request_id),
                        "protected_detail_logged": False,
                    }
                },
            )
            return RecordingMediaWorkerDecision("stale", reason)
        evidence = _fingerprint(promotion_request_id, claim_token, reason)
        try:
            async with connection_pool.connection() as conn:
                try:
                    await authority.reconcile_claimed_intake(
                        promotion_request_id=promotion_request_id,
                        claim_token=claim_token,
                        reason_code="recording_media_intake_result_unknown",
                        evidence_fingerprint=evidence,
                        repository=repo,
                        conn=conn,
                    )
                except Exception:
                    await conn.rollback()
                    raise
                await conn.commit()
        except Exception:
            return RecordingMediaWorkerDecision("stale", reason)
        _report_stop(
            correlation=(promotion_request_id,),
            status="reconciliation_required",
            failure_stage="intake",
            reason_code=reason,
        )
        return RecordingMediaWorkerDecision("reconciliation_required", reason)

    status = result.disposition
    media_id = result.media_id
    if status != "accepted":
        _report_stop(
            correlation=(promotion_request_id,),
            status=status,
            failure_stage="intake",
            reason_code=status,
        )
    _emit(
        event_type="intake_result",
        scope="pre_media_intake",
        result=(
            "accepted"
            if status == "accepted"
            else "rejected"
            if status == "intake_rejected"
            else "reconciliation_required"
        ),
        correlation_values=(promotion_request_id,),
        reason_class=(
            "eligible"
            if status == "accepted"
            else "ineligible"
            if status == "intake_rejected"
            else "conflict"
        ),
    )
    return RecordingMediaWorkerDecision(status, status, media_id=media_id)


def _member_content_type(logical_name: str) -> str:
    if logical_name.lower().endswith(".m3u8"):
        return "application/vnd.apple.mpegurl"
    if logical_name.lower().endswith(".ts"):
        return "video/mp2t"
    raise RecordingMediaWorkerError(
        "recording_media_hls_member_content_type_unknown",
        outcome="failed",
    )


def _output_members(
    result: RecordingMediaHlsAttemptResult,
    stored: tuple[StoredRecordingMediaObject, ...],
) -> tuple[Mapping[str, Any], ...]:
    expected = {
        str(member.relative_path): member for member in result.validation.members
    }
    observed = {member.logical_name: member for member in stored}
    if expected.keys() != observed.keys():
        raise RecordingMediaWorkerError(
            "recording_media_stored_family_membership_conflict"
        )
    playlist_paths = {
        str(playlist.relative_path)
        for playlist in result.validation.inspection.playlists
    }
    entry = str(result.validation.inspection.entry_playlist)
    ordinals = {"entry_manifest": 0, "media_playlist": 0, "segment": 0}
    values: list[Mapping[str, Any]] = []
    for logical_name in sorted(expected):
        integrity = expected[logical_name]
        storage = observed[logical_name]
        if (
            integrity.sha256 != storage.sha256
            or integrity.byte_count != storage.byte_count
        ):
            raise RecordingMediaWorkerError(
                "recording_media_stored_family_integrity_conflict"
            )
        kind = (
            "entry_manifest"
            if logical_name == entry
            else "media_playlist"
            if logical_name in playlist_paths
            else "segment"
        )
        ordinal = ordinals[kind]
        ordinals[kind] += 1
        values.append(
            {
                "member_kind": kind,
                "member_ordinal": ordinal,
                "logical_uri": logical_name,
                "storage_locator": storage.storage_locator,
                "storage_version": storage.storage_version,
                "content_type": storage.content_type,
                "sha256_digest": storage.sha256,
                "byte_count": storage.byte_count,
            }
        )
    return tuple(values)


def _validation_evidence(
    *,
    media_id: str,
    attempt_id: str,
    result: RecordingMediaHlsAttemptResult,
) -> media_authority.RecordingMediaReadinessEvidence:
    output_probe = result.validation.output_probe
    if output_probe is None or len(output_probe.video_streams) != 1:
        raise RecordingMediaWorkerError("recording_media_output_probe_evidence_missing")
    video = output_probe.video_streams[0]
    audio = output_probe.audio_streams[0] if output_probe.audio_streams else None
    inspection = result.validation.inspection
    return media_authority.RecordingMediaReadinessEvidence(
        media_id=media_id,
        attempt_id=attempt_id,
        intake_accepted=True,
        immutable_lineage_registered=True,
        ingest_succeeded=True,
        attempt_closed_and_quiescent=True,
        entry_manifest_present=True,
        media_playlist_count=len(inspection.playlists),
        segment_count=len(inspection.segments),
        all_members_non_empty=True,
        membership_complete=True,
        hls_syntax_valid=True,
        terminal_vod=True,
        video_stream_count=len(output_probe.video_streams),
        video_codec=str(video.codec_name or "").lower(),
        pixel_format=str(video.pixel_format or "").lower(),
        audio_stream_count=len(output_probe.audio_streams),
        audio_codec=(str(audio.codec_name or "").lower() if audio else None),
        segment_container="mpegts",
        orientation_coherent=video.display_rotation_degrees == 0.0,
        duration_coherent=result.validation.duration_coherent,
        timeline_coherent=result.validation.timeline_coherent,
        integrity_complete=True,
        full_terminal_decode=True,
        delivery_resolver_ready=False,
        authorization_abstraction_ready=False,
        storage_hidden=False,
        controlled_manifest_delivered=False,
        controlled_segment_delivered=False,
        fail_closed_delivery=False,
        download_applicability="not_required",
        byte_range_playlist_applicability="not_required",
        ready_range_validation_applicability="not_required",
        unresolved_conflict=False,
    )


async def _prove_delivery_readiness(
    *,
    media_id: str,
    attempt_id: str,
    output_family_id: str,
    repository: Any,
    connection_pool: Any,
    storage: ProtectedRecordingMediaStorage,
) -> None:
    authorizer = InternalRecordingMediaReadinessAuthorizer()
    delivery = RecordingMediaDeliveryService(
        authorizer=authorizer,
        resolver=RepositoryRecordingMediaOutputFamilyResolver(
            repository=repository,
            connection_pool=connection_pool,
        ),
        storage_gateway=ProtectedLocalRecordingMediaDeliveryGateway(
            storage=storage,
            repository=repository,
            connection_pool=connection_pool,
        ),
    )
    capability = authorizer.issue(
        media_id=media_id,
        processing_attempt_id=attempt_id,
        output_family_id=output_family_id,
    )
    request = RecordingMediaDeliveryRequest(
        media_id=media_id,
        processing_attempt_id=attempt_id,
        output_family_id=output_family_id,
        purpose="readiness_probe",
        authorization_context=capability,
    )
    await delivery.controlled_readiness_probe(request)

    try:
        await delivery.controlled_readiness_probe(request)
    except RecordingMediaDeliveryFailure as exc:
        if exc.outcome != "rejected":
            raise RecordingMediaWorkerError(
                "recording_media_delivery_fail_closed_unproven"
            ) from exc
    else:
        raise RecordingMediaWorkerError(
            "recording_media_delivery_capability_replay_permitted"
        )

    membership_capability = authorizer.issue(
        media_id=media_id,
        processing_attempt_id=attempt_id,
        output_family_id=output_family_id,
    )
    membership_request = replace(
        request,
        authorization_context=membership_capability,
    )
    try:
        await delivery.deliver_member(
            membership_request,
            member_reference=str(uuid4()),
        )
    except RecordingMediaDeliveryFailure as exc:
        if exc.outcome != "rejected":
            raise RecordingMediaWorkerError(
                "recording_media_delivery_membership_fail_closed_unproven"
            ) from exc
    else:
        raise RecordingMediaWorkerError("recording_media_delivery_nonmember_permitted")


def _database_is_away(failure: BaseException | None) -> bool:
    """Whether a lost or overloaded database is what ended this step."""

    while failure is not None:
        if isinstance(failure, psycopg.OperationalError):
            return True
        failure = failure.__cause__ or failure.__context__
    return False


async def _wait_out_database(step: Callable[[], Awaitable[_Result]]) -> _Result:
    """Take one step again, for as long as only the database stands in its way.

    Every step given here is one whole transaction, or reads only.  What the
    database broke off left nothing behind, so the repeat starts from the same
    state under the same claim.  If a commit did arrive and only its answer was
    lost, the claim is spent, and the authority refuses the repeat.
    """

    waits = iter(DATABASE_WAITS_SECONDS)
    while True:
        try:
            return await step()
        except Exception as failure:
            wait = next(waits, None) if _database_is_away(failure) else None
            if wait is None:
                raise
            logger.warning(
                "CANONICAL_RECORDING_MEDIA_DATABASE_AWAY",
                extra={
                    "recording_media_worker": {
                        "wait_seconds": wait,
                        "cause": type(failure).__name__,
                        "protected_detail_logged": False,
                    }
                },
            )
        await asyncio.sleep(wait)


async def _authority_result(
    call: Callable[[Any], Awaitable[_Result]],
    *,
    connection_pool: Any,
) -> _Result:
    async def decide() -> _Result:
        async with connection_pool.connection() as conn:
            try:
                result = await call(conn)
            except Exception:
                await conn.rollback()
                raise
            await conn.commit()
        return result

    result = await _wait_out_database(decide)
    heed_stop()
    return result


async def _storage_answers(storage: ProtectedRecordingMediaStorage) -> bool:
    """One bounded question, before an attempt is spent on a silent store."""

    answers = await storage.answers()
    _storage_silence.observe(answers, now=time.monotonic())
    return answers


def _transient_retry_at(
    row: Mapping[str, Any], *, failure_stage: str
) -> datetime | None:
    """When the next try may start, or None when this was the last one."""

    if failure_stage in {"validation", "delivery"}:
        if _repository().postprocessing_claims_exhausted(row):
            return None
        # The delivery claim follows one accepted validation, which is no failure.
        failures = int(row["attempts"]) - (failure_stage == "delivery")
    else:
        # A lesson has more attempts than the worker uses, and the rest are a
        # person's.  One taken in with fewer keeps at least its last for a person.
        failures = int(row["attempt_number"])
        if failures >= min(AUTOMATIC_TRIES, int(row["max_attempts"]) - 1):
            return None
    return transient_retry_at(
        int(settings.recording_media_transient_retry_seconds), failures=failures
    )


async def _schedule_next_try(
    *,
    interrupted: bool,
    row: Mapping[str, Any],
    media_id: str,
    attempt_id: str,
    claim_token: str | None,
    postprocessing_claim_token: str | None,
    failure_stage: str,
    reason_code: str,
    evidence: str,
    repository: Any,
    authority: Any,
    connection_pool: Any,
) -> RecordingMediaWorkerDecision | None:
    """Hand a known transient failure, or an orderly stop, to the authority.

    None means that no try remains or that the next one could not be recorded.
    The caller then parks the lesson for reconciliation as before.
    """

    try:
        next_attempt_at = _transient_retry_at(row, failure_stage=failure_stage)
        if next_attempt_at is None:
            return None
        decide = authority.retry_after_transient_failure
        if interrupted:
            # Nothing went wrong, so there is nothing to wait for.
            next_attempt_at = datetime.now(UTC)
            decide = authority.resume_after_orderly_stop
        await _authority_result(
            lambda conn: decide(
                media_id=media_id,
                attempt_id=attempt_id,
                claim_token=claim_token,
                validation_claim_token=postprocessing_claim_token,
                failure_stage=failure_stage,
                reason_code=reason_code,
                evidence_fingerprint=evidence,
                next_attempt_at=next_attempt_at,
                repository=repository,
                conn=conn,
            ),
            connection_pool=connection_pool,
        )
    except Exception as exc:
        logger.warning(
            "CANONICAL_RECORDING_MEDIA_RETRY_NOT_RECORDED",
            extra={
                "recording_media_worker": {
                    "failure_stage": failure_stage,
                    "cause": type(exc).__name__,
                    "protected_detail_logged": False,
                }
            },
        )
        return None
    logger.warning(
        "CANONICAL_RECORDING_MEDIA_RETRY_SCHEDULED",
        extra={
            "recording_media_worker": {
                "failure_stage": failure_stage,
                "reason_code": reason_code,
                "next_attempt_at": next_attempt_at.isoformat(timespec="seconds"),
                "protected_detail_logged": False,
            }
        },
    )
    _emit(
        event_type="retry",
        scope="media",
        result="retryable",
        correlation_values=(media_id, attempt_id),
        reason_class="temporarily_unavailable",
        retry_status="authorized",
    )
    return RecordingMediaWorkerDecision(
        "retry_scheduled",
        reason_code,
        media_id=media_id,
        processing_attempt_id=attempt_id,
    )


def _report_stop(
    *, correlation: tuple[str, ...], status: str, failure_stage: str, reason_code: str
) -> None:

    written = status != "stale"
    logger.log(
        logging.ERROR if written else logging.WARNING,
        "CANONICAL_RECORDING_MEDIA_LESSON_STOPPED"
        if written
        else "CANONICAL_RECORDING_MEDIA_OUTCOME_NOT_RECORDED",
        extra={
            "recording_media_worker": {
                "status": status,
                "failure_stage": failure_stage,
                "reason_code": _safe_reason(reason_code),
                # Tells two stopped lessons apart without naming either.
                "correlation": _correlation(*correlation),
                "protected_detail_logged": False,
            }
        },
    )


async def _record_terminal_problem(
    *,
    row: Mapping[str, Any],
    reason_code: str,
    outcome: str,
    failure_stage: str,
    attempt_closed: bool,
    postprocessing_claim_token: str | None = None,
    repository: Any,
    authority: Any,
    connection_pool: Any,
) -> RecordingMediaWorkerDecision:
    media_id = _required(row, "media_id", "media_asset_id")
    attempt_id = _required(row, "processing_attempt_id")
    claim_token = None if attempt_closed else _required(row, "claim_token")
    evidence = _fingerprint(media_id, attempt_id, failure_stage, reason_code)
    if outcome in {"retryable", "interrupted"} and (
        claim_token or postprocessing_claim_token
    ):
        scheduled = await _schedule_next_try(
            interrupted=outcome == "interrupted",
            row=row,
            media_id=media_id,
            attempt_id=attempt_id,
            claim_token=claim_token,
            postprocessing_claim_token=postprocessing_claim_token,
            failure_stage=failure_stage,
            reason_code=reason_code,
            evidence=evidence,
            repository=repository,
            authority=authority,
            connection_pool=connection_pool,
        )
        if scheduled is not None:
            return scheduled
    try:
        if outcome in {"failed", "rejected"}:
            result = await _authority_result(
                lambda conn: authority.record_deterministic_failure(
                    media_id=media_id,
                    attempt_id=attempt_id,
                    claim_token=claim_token,
                    validation_claim_token=postprocessing_claim_token,
                    failure_stage=failure_stage,
                    reason_code=reason_code,
                    evidence_fingerprint=evidence,
                    repository=repository,
                    conn=conn,
                ),
                connection_pool=connection_pool,
            )
            status = result.disposition
        else:
            result = await _authority_result(
                lambda conn: authority.require_reconciliation(
                    media_id=media_id,
                    attempt_id=attempt_id,
                    claim_token=claim_token,
                    validation_claim_token=postprocessing_claim_token,
                    reason_code=reason_code,
                    evidence_fingerprint=evidence,
                    repository=repository,
                    conn=conn,
                ),
                connection_pool=connection_pool,
            )
            status = result.disposition
    except Exception:
        status = "stale"
    _report_stop(
        correlation=(media_id, attempt_id),
        status=status,
        failure_stage=failure_stage,
        reason_code=reason_code,
    )
    _emit(
        event_type=("failure" if status == "failed" else "reconciliation"),
        scope="media",
        result=("failed" if status == "failed" else "reconciliation_required"),
        correlation_values=(media_id, attempt_id),
        resulting_state=("failed" if status == "failed" else "reconciliation_required"),
        reason_class=(
            "validation_invalid" if status == "failed" else "attempt_unknown"
        ),
        attempt_status=("failed" if status == "failed" else "unknown"),
    )
    return RecordingMediaWorkerDecision(
        status,
        reason_code,
        media_id=media_id,
        processing_attempt_id=attempt_id,
    )


async def process_next_cleanup(
    *,
    repository: Any | None = None,
    connection_pool: Any = pool,
    runtime: RecordingMediaRuntime | None = None,
) -> RecordingMediaWorkerDecision:
    """Execute one claimed Media-owned physical cleanup obligation."""

    repo = repository or _repository()
    async with connection_pool.connection() as conn:
        claimed = await repo.claim_next_media_cleanup(conn=conn)
        await conn.commit()
    if claimed is None:
        return RecordingMediaWorkerDecision("idle", "recording_media_cleanup_idle")
    row = dict(_mapping(claimed))
    cleanup_id = _required(row, "cleanup_obligation_id")
    media_id = _required(row, "media_id", "media_asset_id")
    claim_token = _required(row, "cleanup_claim_token", "claim_token")
    active_runtime = runtime or _runtime()
    succeeded = False
    reason_code = "recording_media_cleanup_storage_failed"
    try:
        # Physical absence is idempotent success: the obligation asks for
        # absence, not proof that this attempt removed the last byte.
        await active_runtime.storage.delete_media(media_id=media_id)
        succeeded = True
        reason_code = "recording_media_cleanup_succeeded"
    except RecordingMediaStorageFailure as exc:
        reason_code = _exception_reason(exc)
    except Exception as exc:
        reason_code = _exception_reason(exc)

    async with connection_pool.connection() as conn:
        try:
            finished = await repo.finish_media_cleanup(
                cleanup_obligation_id=cleanup_id,
                claim_token=claim_token,
                succeeded=succeeded,
                reason_code=reason_code,
                conn=conn,
            )
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    if finished is None:
        return RecordingMediaWorkerDecision(
            "stale", "recording_media_cleanup_claim_stale", media_id=media_id
        )
    status = "cleanup_succeeded" if succeeded else "reconciliation_required"
    _emit(
        event_type="deletion",
        scope="media",
        result="completed" if succeeded else "reconciliation_required",
        correlation_values=(media_id, cleanup_id),
        resulting_state="deleted",
        reason_class="authorized_deletion" if succeeded else "unknown",
    )
    return RecordingMediaWorkerDecision(status, reason_code, media_id=media_id)


async def process_next_media_work(
    *,
    repository: Any | None = None,
    authority: Any = media_authority,
    connection_pool: Any = pool,
    runtime: RecordingMediaRuntime | None = None,
) -> RecordingMediaWorkerDecision:
    repo = repository or _repository()
    claim_started = asyncio.get_running_loop().time()
    claim = _Claim()

    async def record(**problem: Any) -> RecordingMediaWorkerDecision:
        return await _finish(
            _record_terminal_problem(
                row=claim.row,
                repository=repo,
                authority=authority,
                connection_pool=connection_pool,
                **problem,
            )
        )

    try:
        idle = await _claim_work(
            claim,
            repo.claim_next_media_work,
            runtime=runtime,
            connection_pool=connection_pool,
            nothing_waits="recording_media_processing_idle",
        )
    except (Exception, asyncio.CancelledError) as exc:
        if claim.row:
            await record(
                reason_code=_unstarted_because(exc),
                outcome="interrupted",
                failure_stage="ingest",
                attempt_closed=False,
            )
        raise
    if idle is not None or claim.runtime is None:
        return RecordingMediaWorkerDecision(
            "idle", idle or "recording_media_processing_idle"
        )
    active_runtime = claim.runtime
    media_id = _required(claim.row, "media_id", "media_asset_id")
    attempt_id = _required(claim.row, "processing_attempt_id")
    claim_token = _required(claim.row, "claim_token")
    failure_stage = "ingest"
    attempt_closed = False
    staging_family_root: Path | None = None
    work = _LeasedWork()
    try:
        async with _claim_deadline(claim_started) as deadline:
            await _authority_result(
                lambda conn: authority.begin_processing(
                    processing_attempt_id=attempt_id,
                    claim_token=claim_token,
                    repository=repo,
                    conn=conn,
                ),
                connection_pool=connection_pool,
            )
            registration_value = await _authority_result(
                lambda conn: repo.load_media_source_registration(
                    media_asset_id=media_id, conn=conn
                ),
                connection_pool=connection_pool,
            )
            if not isinstance(registration_value, Mapping):
                raise RecordingMediaWorkerError(
                    "recording_media_source_registration_missing"
                )
            registration = RecordingMediaSourceRegistration.from_mapping(
                registration_value
            )
            await active_runtime.tool_runner.verify_toolchain()
            async with active_runtime.source_resolver.open(registration) as lease:
                with work:
                    source_probe = await active_runtime.tool_runner.probe(
                        lease.local_path,
                        include_timestamp_evidence=False,
                    )
                    execution_kind = select_processing_class(source_probe)
                    ingested = await active_runtime.storage.ingest_source(
                        media_id=media_id,
                        source_path=lease.local_path,
                        expected_sha256=registration.accepted_source_sha256_digest,
                        expected_byte_count=registration.accepted_source_byte_count,
                    )
            ingest_result = await _authority_result(
                lambda conn: authority.accept_ingest_completion(
                    processing_attempt_id=attempt_id,
                    claim_token=claim_token,
                    execution_kind=execution_kind,
                    storage_locator=ingested.storage_locator,
                    storage_version=ingested.storage_version,
                    sha256_digest=ingested.sha256,
                    byte_count=ingested.byte_count,
                    repository=repo,
                    conn=conn,
                ),
                connection_pool=connection_pool,
            )
            if ingest_result.media_id not in {None, media_id}:
                raise RecordingMediaWorkerError(
                    "recording_media_ingest_authority_lineage_conflict"
                )

            failure_stage = "processing"
            async with active_runtime.storage.open_protected_object(
                storage_locator=ingested.storage_locator
            ) as source_path:
                with work:
                    hls_result = await process_recording_media_hls_attempt(
                        source_path=source_path,
                        workspace_root=active_runtime.work_root,
                        media_identity=media_id,
                        attempt_identity=attempt_id,
                        accepted_source_duration_seconds=(
                            registration.accepted_source_duration_seconds
                        ),
                        runner=active_runtime.tool_runner,
                        ffmpeg_executable=(
                            active_runtime.tool_runner.ffmpeg_executable
                        ),
                        segment_seconds=settings.recording_media_hls_segment_seconds,
                        timeout_seconds=float(
                            settings.recording_media_processing_timeout_seconds
                        ),
                    )
                staging_family_root = hls_result.validation.family.root
            if hls_result.processing_class != execution_kind:
                raise RecordingMediaWorkerError(
                    "recording_media_processing_class_changed_after_ingest"
                )
            member_specs = tuple(
                (
                    str(member.relative_path),
                    _member_content_type(str(member.relative_path)),
                )
                for member in hls_result.validation.members
            )
            stored_family = await active_runtime.storage.publish_hls_family(
                media_id=media_id,
                attempt_id=attempt_id,
                source_directory=hls_result.validation.family.root,
                members=member_specs,
            )
            output_members = _output_members(hls_result, stored_family)
            output_result = await _authority_result(
                lambda conn: authority.accept_output_family(
                    processing_attempt_id=attempt_id,
                    claim_token=claim_token,
                    output_members=output_members,
                    repository=repo,
                    conn=conn,
                ),
                connection_pool=connection_pool,
            )
            attempt_closed = True
            output_family_id = output_result.output_family_id
            if not output_family_id:
                raise RecordingMediaWorkerError(
                    "recording_media_output_family_identity_missing"
                )

    except (Exception, asyncio.CancelledError) as exc:
        reason, outcome = _claim_failure(exc, deadline=deadline, work=work)
        decision = await record(
            reason_code=reason,
            outcome=outcome,
            failure_stage=failure_stage,
            attempt_closed=attempt_closed,
        )
        if isinstance(exc, asyncio.CancelledError):
            raise
        return decision
    finally:
        await _cleanup_attempt_workspace(
            work_root=active_runtime.work_root,
            family_root=staging_family_root,
        )

    observation = hls_result.safe_observation()
    _emit(
        event_type="output_summary",
        scope="media",
        result="completed",
        correlation_values=(media_id, attempt_id),
        processing_mode=observation.processing_class,
        attempt_status="succeeded",
        output_counts=RecordingMediaOutputCounts(
            manifest_count=1,
            playlist_count=observation.playlist_count,
            segment_count=observation.segment_count,
            required_member_count=(
                observation.playlist_count + observation.segment_count
            ),
        ),
    )
    return RecordingMediaWorkerDecision(
        "validating",
        "recording_media_output_accepted",
        media_id=media_id,
        processing_attempt_id=attempt_id,
    )


async def process_next_postprocessing(
    *,
    repository: Any | None = None,
    authority: Any = media_authority,
    connection_pool: Any = pool,
    runtime: RecordingMediaRuntime | None = None,
) -> RecordingMediaWorkerDecision:
    """Resume one durably fenced validation or delivery obligation."""

    repo = repository or _repository()
    claim_started = asyncio.get_running_loop().time()
    claim = _Claim()

    async def record(*, reason_code: str, outcome: str) -> RecordingMediaWorkerDecision:
        stage = str(claim.row.get("work_stage") or "")
        return await _finish(
            _record_terminal_problem(
                row=claim.row,
                reason_code=reason_code,
                outcome=outcome,
                failure_stage=(
                    stage if stage in {"validation", "delivery"} else "validation"
                ),
                attempt_closed=True,
                postprocessing_claim_token=_required(
                    claim.row, "validation_claim_token"
                ),
                repository=repo,
                authority=authority,
                connection_pool=connection_pool,
            )
        )

    try:
        idle = await _claim_work(
            claim,
            repo.claim_next_postprocessing,
            runtime=runtime,
            connection_pool=connection_pool,
            nothing_waits="recording_media_postprocessing_idle",
        )
    except (Exception, asyncio.CancelledError) as exc:
        if claim.row:
            await record(reason_code=_unstarted_because(exc), outcome="interrupted")
        raise
    if idle is not None or claim.runtime is None:
        return RecordingMediaWorkerDecision(
            "idle", idle or "recording_media_postprocessing_idle"
        )
    active_runtime = claim.runtime
    row = claim.row
    media_id = _required(row, "media_id", "media_asset_id")
    attempt_id = _required(row, "processing_attempt_id")
    output_family_id = _required(row, "output_family_id")
    validation_claim_token = _required(row, "validation_claim_token")
    work_stage = _required(row, "work_stage")
    if work_stage not in {"validation", "delivery"}:
        return await record(
            reason_code="recording_media_postprocessing_stage_invalid",
            outcome="reconciliation_required",
        )

    work = _LeasedWork()
    try:
        async with _claim_deadline(claim_started) as deadline:
            if work_stage == "validation":
                toolchain = await active_runtime.tool_runner.verify_toolchain()
                async with _open_accepted_ingest(
                    row=row,
                    storage=active_runtime.storage,
                ) as (source_path, accepted_ingest):
                    with work:
                        source_probe = await active_runtime.tool_runner.probe(
                            source_path,
                            include_timestamp_evidence=False,
                        )
                execution_kind = select_processing_class(source_probe)
                if execution_kind != _required(row, "execution_kind"):
                    raise RecordingMediaWorkerError(
                        "recording_media_processing_class_changed_during_validation"
                    )
                async with active_runtime.storage.open_protected_hls_family(
                    media_id=media_id,
                    attempt_id=attempt_id,
                ) as family_root:
                    with work:
                        validation = await validate_hls_vod_family(
                            family=HlsAttemptFamily(
                                root=family_root,
                                entry_playlist=family_root / "index.m3u8",
                                segment_pattern=family_root / "segment_%05d.ts",
                            ),
                            source_probe=source_probe,
                            accepted_source_duration_seconds=(
                                accepted_ingest.accepted_source_duration_seconds
                            ),
                            runner=active_runtime.tool_runner,
                            ffmpeg_executable=(
                                active_runtime.tool_runner.ffmpeg_executable
                            ),
                            timeout_seconds=float(
                                settings.recording_media_processing_timeout_seconds
                            ),
                        )
                evidence = _validation_evidence(
                    media_id=media_id,
                    attempt_id=attempt_id,
                    result=RecordingMediaHlsAttemptResult(execution_kind, validation),
                )
                result = await _authority_result(
                    lambda conn: authority.accept_validation(
                        media_id=media_id,
                        attempt_id=attempt_id,
                        validation_claim_token=validation_claim_token,
                        toolchain_version=_toolchain_version(toolchain),
                        evidence=evidence,
                        repository=repo,
                        conn=conn,
                    ),
                    connection_pool=connection_pool,
                )
                if (
                    result.disposition != "validating"
                    or not result.validation_evidence_id
                ):
                    raise RecordingMediaWorkerError(
                        "recording_media_validation_authority_result_invalid"
                    )
                _emit(
                    event_type="validation",
                    scope="media",
                    result="accepted",
                    correlation_values=(media_id, attempt_id),
                    prior_state="validating",
                    resulting_state="validating",
                    reason_class="eligible",
                )
                return RecordingMediaWorkerDecision(
                    "delivery_pending",
                    "recording_media_validation_accepted",
                    media_id=media_id,
                    processing_attempt_id=attempt_id,
                )

            validation_evidence_id = _required(row, "validation_evidence_id")
            # MP.1 requires the exact APA source to remain present, readable, and
            # stable inside Media's accepted ingest boundary when ready is set.
            async with _open_accepted_ingest(
                row=row,
                storage=active_runtime.storage,
            ):
                pass
            await _wait_out_database(
                lambda: _prove_delivery_readiness(
                    media_id=media_id,
                    attempt_id=attempt_id,
                    output_family_id=output_family_id,
                    repository=repo,
                    connection_pool=connection_pool,
                    storage=active_runtime.storage,
                )
            )
            delivery_evidence = media_authority.RecordingMediaDeliveryReadinessEvidence(
                media_id=media_id,
                attempt_id=attempt_id,
                delivery_resolver_ready=True,
                authorization_abstraction_ready=True,
                storage_hidden=True,
                controlled_manifest_delivered=True,
                controlled_segment_delivered=True,
                fail_closed_delivery=True,
                download_applicability="not_required",
                byte_range_playlist_applicability="not_required",
                ready_range_validation_applicability="not_required",
            )
            result = await _authority_result(
                lambda conn: authority.accept_ready(
                    media_id=media_id,
                    attempt_id=attempt_id,
                    validation_evidence_id=validation_evidence_id,
                    validation_claim_token=validation_claim_token,
                    evidence=delivery_evidence,
                    repository=repo,
                    conn=conn,
                ),
                connection_pool=connection_pool,
            )
            if result.disposition != "ready":
                raise RecordingMediaWorkerError(
                    "recording_media_ready_authority_result_invalid"
                )
            _emit(
                event_type="ready",
                scope="media",
                result="completed",
                correlation_values=(media_id, attempt_id),
                prior_state="validating",
                resulting_state="ready",
                terminal_outcome="successful_media_completion",
            )
            return RecordingMediaWorkerDecision(
                "ready",
                "recording_media_ready",
                media_id=media_id,
                processing_attempt_id=attempt_id,
            )
    except (Exception, asyncio.CancelledError) as exc:
        reason, outcome = _claim_failure(exc, deadline=deadline, work=work)
        decision = await record(reason_code=reason, outcome=outcome)
        if isinstance(exc, asyncio.CancelledError):
            raise
        return decision


async def _recover_stale(
    *,
    repository: Any,
    connection_pool: Any,
    batch_size: int,
) -> None:
    now = datetime.now(UTC)
    stale_before = now - timedelta(
        seconds=max(1, int(settings.recording_media_stale_lock_seconds))
    )
    next_attempt_at = now + timedelta(
        seconds=max(1, int(settings.recording_media_retry_seconds))
    )
    async with connection_pool.connection() as conn:
        try:
            await repository.release_stale_promotion_intakes(
                stale_before=stale_before,
                next_attempt_at=next_attempt_at,
                limit=batch_size,
                conn=conn,
            )
            abandoned = await repository.release_stale_media_work(
                stale_before=stale_before,
                limit=batch_size,
                conn=conn,
            )
            checks = await repository.release_stale_postprocessing(
                stale_before=stale_before,
                next_attempt_at=next_attempt_at,
                limit=batch_size,
                conn=conn,
            )
            await repository.release_stale_media_cleanup(
                stale_before=stale_before,
                limit=batch_size,
                conn=conn,
            )
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    if abandoned or checks:
        removed = await asyncio.to_thread(
            _remove_abandoned_files,
            Path(settings.recording_media_work_root),
            older_than_seconds=float(settings.recording_media_stale_lock_seconds),
        )
        logger.warning(
            "CANONICAL_RECORDING_MEDIA_ABANDONED_CLAIMS_TAKEN_BACK",
            extra={
                "recording_media_worker": {
                    "claims": len(abandoned or ()) + len(checks or ()),
                    "work_directories_removed": removed,
                    "protected_detail_logged": False,
                }
            },
        )
    parked = [*(abandoned or ())]
    parked += [row for row in checks or () if row["work_state"] != "pending"]
    for row in parked:
        _report_stop(
            correlation=(str(row["media_asset_id"]), str(row["processing_attempt_id"])),
            status="reconciliation_required",
            failure_stage=str(row.get("work_stage") or "processing"),
            reason_code=str(row["last_reason_code"]),
        )


async def run_once(
    *,
    verification_mode: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
    repository: Any | None = None,
    authority: Any = media_authority,
    connection_pool: Any = pool,
    runtime: RecordingMediaRuntime | None = None,
) -> RecordingMediaWorkerRun:
    """Run one bounded intake/Media batch; verification is entirely idle."""

    if verification_mode:
        return RecordingMediaWorkerRun()
    bounded_batch = max(1, min(MAX_BATCH_SIZE, int(batch_size)))
    repo = repository or _repository()
    await _recover_stale(
        repository=repo,
        connection_pool=connection_pool,
        batch_size=bounded_batch,
    )
    intake_processed = 0
    media_processed = 0
    postprocessing_processed = 0
    cleanup_processed = 0
    failed = 0
    reconciliation = 0
    for _ in range(bounded_batch):
        decision = await process_next_intake(
            repository=repo,
            authority=authority,
            connection_pool=connection_pool,
        )
        if decision.status == "idle":
            break
        intake_processed += 1
        failed += int(decision.status in {"failed", "stale"})
        reconciliation += int(decision.status == "reconciliation_required")
    active_runtime = runtime
    for _ in range(bounded_batch):
        with processors() as free:
            if not free:
                break
            decision = await process_next_media_work(
                repository=repo,
                authority=authority,
                connection_pool=connection_pool,
                runtime=active_runtime,
            )
        if decision.status == "idle":
            break
        media_processed += 1
        failed += int(decision.status in {"failed", "stale"})
        reconciliation += int(decision.status == "reconciliation_required")
    # Two bounded passes permit a validation claim to advance to delivery in
    # the same poll without coupling either proof to output publication.
    for _ in range(bounded_batch * 2):
        with processors() as free:
            if not free:
                break
            decision = await process_next_postprocessing(
                repository=repo,
                authority=authority,
                connection_pool=connection_pool,
                runtime=active_runtime,
            )
        if decision.status == "idle":
            break
        postprocessing_processed += 1
        failed += int(decision.status in {"failed", "stale"})
        reconciliation += int(decision.status == "reconciliation_required")
    for _ in range(bounded_batch):
        decision = await process_next_cleanup(
            repository=repo,
            connection_pool=connection_pool,
            runtime=active_runtime,
        )
        if decision.status == "idle":
            break
        cleanup_processed += 1
        failed += int(decision.status == "stale")
        reconciliation += int(decision.status == "reconciliation_required")
    return RecordingMediaWorkerRun(
        intake_processed=intake_processed,
        media_processed=media_processed,
        postprocessing_processed=postprocessing_processed,
        cleanup_processed=cleanup_processed,
        failed=failed,
        reconciliation_required=reconciliation,
    )


async def _verification_idle_loop() -> None:
    while True:
        await asyncio.sleep(3600)


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    global _last_failure_reason, _last_processed_count
    while True:
        try:
            result = await run_once(batch_size=batch_size)
            _last_processed_count = (
                result.intake_processed
                + result.media_processed
                + result.postprocessing_processed
                + result.cleanup_processed
            )
            _last_failure_reason = None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _last_failure_reason = _exception_reason(exc)
            logger.error(
                "CANONICAL_RECORDING_MEDIA_WORKER_FAILED",
                extra={
                    "recording_media_worker": {
                        "reason_code": _last_failure_reason,
                        "protected_detail_logged": False,
                    }
                },
            )
        heed_stop()
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool = False,
    verification_mode: bool = False,
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> None:
    """Start only when explicitly enabled; disabled mode has zero side effects."""

    global _worker_task, _verification_mode
    if not enabled or (_worker_task is not None and not _worker_task.done()):
        return
    interval = max(1, int(poll_interval_seconds))
    bounded_batch = max(1, min(MAX_BATCH_SIZE, int(batch_size)))
    _verification_mode = verification_mode
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
    else:
        _worker_task = asyncio.create_task(
            _poll_loop(
                poll_interval_seconds=interval,
                batch_size=bounded_batch,
            )
        )


async def stop_worker() -> None:
    global _worker_task, _verification_mode
    task = _worker_task
    _worker_task = None
    _verification_mode = False
    if task is None:
        return
    tell_to_stop(task)
    try:
        await task
    except asyncio.CancelledError:
        pass


def get_metrics() -> Mapping[str, object]:
    snapshot = _observability.metrics.snapshot().to_mapping()
    return {
        **snapshot,
        "worker_running": _worker_task is not None and not _worker_task.done(),
        "verification_mode": _verification_mode,
        "last_failure_reason": _last_failure_reason,
        "last_processed_count": _last_processed_count,
    }


__all__ = [
    "RecordingMediaRuntime",
    "RecordingMediaWorkerDecision",
    "RecordingMediaWorkerRun",
    "get_metrics",
    "process_next_cleanup",
    "process_next_intake",
    "process_next_media_work",
    "process_next_postprocessing",
    "run_once",
    "start_worker",
    "stop_worker",
]
