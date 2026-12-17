from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import logging
from typing import Any, Literal
from uuid import UUID

from ..db import pool
from ..repositories import classrooms as classrooms_repo
from ..repositories import provider_room_mappings as room_mapping_repo
from ..repositories import provider_tokens as provider_token_repo
from . import classroom_provider_room_lifecycle_service as lifecycle_service
from . import classroom_provider_token_service as provider_token_service
from . import livekit


logger = logging.getLogger(__name__)

AUTHORITY_ID = "LC02-PRR-IMPLEMENTATION-2026-07-17-v1"
SERVICE_NAME = "provider_room_reconciliation"
PROVIDER_NAME = "livekit"

FailureClass = Literal[
    "retryable",
    "permanent",
    "integrity_invalid",
    "operator_review",
    "exhausted",
]

CandidateClass = Literal[
    "active_live_transport",
    "legacy_terminal_cleanup",
    "ending_token_horizon",
    "ending_final_cleanup",
    "canonical_identity_invalid",
    "canonical_nonterminal_mismatch",
    "mapping_identity_invalid",
    "stale",
]

ProviderOperation = Literal["create_room", "delete_room", "none"]


class ProviderRoomReconciliationError(RuntimeError):
    pass


class ProviderRoomReconciliationIntegrityError(ProviderRoomReconciliationError):
    pass


@dataclass(frozen=True, slots=True)
class ProviderRoomReconciliationPolicy:
    batch_size: int = 25
    max_attempts: int = 5
    retry_base_seconds: int = 30
    retry_max_seconds: int = 15 * 60

    def __post_init__(self) -> None:
        if not 1 <= self.batch_size <= 100:
            raise ValueError("provider_room_reconciliation_batch_size_invalid")
        if not 1 <= self.max_attempts <= 25:
            raise ValueError("provider_room_reconciliation_max_attempts_invalid")
        if self.retry_base_seconds <= 0 or self.retry_max_seconds <= 0:
            raise ValueError("provider_room_reconciliation_retry_delay_invalid")
        if self.retry_base_seconds > self.retry_max_seconds:
            raise ValueError("provider_room_reconciliation_retry_range_invalid")

    def retry_delay(self, attempt_number: int) -> timedelta:
        multiplier = 2 ** max(0, int(attempt_number) - 1)
        seconds = min(self.retry_base_seconds * multiplier, self.retry_max_seconds)
        return timedelta(seconds=seconds)


@dataclass(frozen=True, slots=True)
class ProviderRoomFailureClassification:
    failure_class: FailureClass
    reason_code: str
    attempt_number: int
    next_eligible_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProviderRoomReconciliationResult:
    room_mapping_id: str
    candidate_class: CandidateClass
    outcome: str
    reason_code: str
    mapping_status_before: str | None
    mapping_status_after: str | None
    provider_operation: ProviderOperation = "none"
    provider_effect_observed: bool = False
    failure_class: FailureClass | None = None
    attempt_number: int = 0
    next_eligible_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProviderRoomReconciliationSummary:
    provider_name: str
    discovered_count: int
    processed_count: int
    skipped_count: int
    outcome_counts: dict[str, int]
    candidate_counts: dict[str, int]
    results: tuple[ProviderRoomReconciliationResult, ...] = field(default_factory=tuple)
    runtime_enabled: bool = False
    health: str = "available"


@dataclass(frozen=True, slots=True)
class ProviderRoomReconciliationOperationalSummary:
    provider_name: str
    active_count: int
    ending_count: int
    ended_count: int
    failed_count: int
    oldest_candidate_at: datetime | None
    last_safe_failure_class: FailureClass | None
    runtime_enabled: bool = False
    worker_present: bool = False
    health: str = "available"


CreateRoom = Callable[..., Awaitable[livekit.LiveKitRoomTransportResult]]
DeleteRoom = Callable[..., Awaitable[livekit.LiveKitRoomShutdownResult]]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _parse_gathering_id(*, classroom_id: str, activity_key: str) -> str:
    prefix = f"classroom:{classroom_id}:gathering:"
    if not activity_key.startswith(prefix):
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_mapping_activity_key_invalid"
        )
    raw_gathering_id = activity_key.removeprefix(prefix)
    try:
        gathering_id = str(UUID(raw_gathering_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_mapping_gathering_identity_invalid"
        ) from exc
    expected_key = f"classroom:{classroom_id}:gathering:{gathering_id}"
    if activity_key != expected_key:
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_mapping_activity_key_invalid"
        )
    return gathering_id


def _expected_room_name(*, classroom_id: str, gathering_id: str) -> str:
    # LC-02A owns this deterministic naming function and is immutable in LC-02B.
    return lifecycle_service._provider_room_name(  # noqa: SLF001
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )


def _safe_metadata(
    *,
    result: str,
    reason_code: str,
    classroom_id: str,
    gathering_id: str | None,
    candidate_class: CandidateClass,
    provider_operation: ProviderOperation,
    expected_room_name: str | None,
    failure_class: FailureClass | None = None,
    attempt_count: int = 0,
    next_eligible_at: datetime | None = None,
    token_horizon: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    maximum_token_expires_at = (
        token_horizon.get("maximum_token_expires_at") if token_horizon else None
    )
    return {
        "authority_id": AUTHORITY_ID,
        "reconciliation_service": SERVICE_NAME,
        "provider_name": PROVIDER_NAME,
        "classroom_id": classroom_id,
        "gathering_id": gathering_id,
        "candidate_class": candidate_class,
        "provider_operation": provider_operation,
        "result": result,
        "reason_code": reason_code,
        "failure_class": failure_class,
        "attempt_count": int(attempt_count),
        "next_eligible_at": next_eligible_at.isoformat()
        if next_eligible_at
        else None,
        "provider_room_name_hash": _sha256(expected_room_name)
        if expected_room_name
        else None,
        "provider_room_identifier_persisted": False,
        "provider_secret_persisted": False,
        "provider_raw_payload_persisted": False,
        "canonical_lifecycle_read_only": True,
        "canonical_lifecycle_mutation": False,
        "token_issuance": False,
        "worker_mutation": False,
        "recording_mutation": False,
        "replay_mutation": False,
        "presence_mutation": False,
        "attendance_mutation": False,
        "token_horizon_status": token_horizon.get("status")
        if token_horizon
        else None,
        "maximum_token_expires_at": maximum_token_expires_at.isoformat()
        if isinstance(maximum_token_expires_at, datetime)
        else None,
    }


def _emit_result(result: ProviderRoomReconciliationResult) -> None:
    logger.info(
        "provider_room_reconciliation_completed",
        extra={
            "provider_room_reconciliation": {
                "authority_id": AUTHORITY_ID,
                "provider_name": PROVIDER_NAME,
                "room_mapping_id": result.room_mapping_id,
                "candidate_class": result.candidate_class,
                "outcome": result.outcome,
                "reason_code": result.reason_code,
                "failure_class": result.failure_class,
                "provider_operation": result.provider_operation,
                "mapping_status_before": result.mapping_status_before,
                "mapping_status_after": result.mapping_status_after,
                "provider_room_identifier_logged": False,
                "provider_secret_logged": False,
                "provider_raw_payload_logged": False,
                "canonical_lifecycle_mutation": False,
                "worker_mutation": False,
                "recording_mutation": False,
                "replay_mutation": False,
                "presence_mutation": False,
                "attendance_mutation": False,
            }
        },
    )


def classify_provider_room_reconciliation_failure(
    exc: BaseException,
    *,
    attempt_number: int,
    evaluated_at: datetime,
    policy: ProviderRoomReconciliationPolicy,
) -> ProviderRoomFailureClassification:

    if isinstance(exc, ProviderRoomReconciliationIntegrityError):
        reason_code = _normalize_text(str(exc)) or (
            "provider_room_reconciliation_integrity_invalid"
        )
        failure_class: FailureClass = "integrity_invalid"
    elif isinstance(exc, livekit.LiveKitRESTError):
        reason_code = _normalize_text(exc.reason_code) or (
            "provider_room_reconciliation_provider_failure"
        )
        provider_failure_class = _normalize_text(exc.failure_class)
        status_code = exc.status_code
        if provider_failure_class in {"timeout", "network"}:
            failure_class = "retryable"
        elif provider_failure_class == "configuration":
            failure_class = "permanent"
        elif provider_failure_class == "integrity_invalid":
            failure_class = "integrity_invalid"
        elif status_code in {408, 429} or (
            status_code is not None and 500 <= status_code <= 599
        ):
            failure_class = "retryable"
        elif status_code is not None and 400 <= status_code <= 499:
            failure_class = "permanent"
        elif provider_failure_class == "operator_review":
            failure_class = "operator_review"
        elif reason_code in {
            "livekit_provider_timeout",
            "livekit_provider_unavailable",
        }:
            failure_class = "retryable"
        elif reason_code in {"livekit_config_missing", "livekit_config_invalid"}:
            failure_class = "permanent"
        else:
            failure_class = "operator_review"
    else:
        reason_code = "provider_room_reconciliation_unknown_failure"
        failure_class = "operator_review"

    normalized_attempt = max(1, int(attempt_number))
    if failure_class == "retryable" and normalized_attempt >= policy.max_attempts:
        return ProviderRoomFailureClassification(
            failure_class="exhausted",
            reason_code="provider_room_reconciliation_retry_exhausted",
            attempt_number=normalized_attempt,
        )
    if failure_class == "retryable":
        return ProviderRoomFailureClassification(
            failure_class="retryable",
            reason_code=reason_code,
            attempt_number=normalized_attempt,
            next_eligible_at=_as_aware_utc(evaluated_at)
            + policy.retry_delay(normalized_attempt),
        )
    return ProviderRoomFailureClassification(
        failure_class=failure_class,
        reason_code=reason_code,
        attempt_number=normalized_attempt,
    )


def _prior_attempt_state(
    row: Mapping[str, Any] | None,
) -> tuple[int, datetime | None, FailureClass | None]:
    metadata = row.get("audit_metadata") if row else None
    if not isinstance(metadata, Mapping):
        return 0, None, None
    try:
        attempt_count = max(0, int(metadata.get("attempt_count") or 0))
    except (TypeError, ValueError):
        attempt_count = 0
    next_eligible_at: datetime | None = None
    raw_next_eligible_at = _normalize_text(metadata.get("next_eligible_at"))
    if raw_next_eligible_at:
        try:
            next_eligible_at = _as_aware_utc(
                datetime.fromisoformat(raw_next_eligible_at.replace("Z", "+00:00"))
            )
        except ValueError:
            next_eligible_at = None
    raw_failure_class = _normalize_text(metadata.get("failure_class"))
    failure_class: FailureClass | None = (
        raw_failure_class  # type: ignore[assignment]
        if raw_failure_class
        in {
            "retryable",
            "permanent",
            "integrity_invalid",
            "operator_review",
            "exhausted",
        }
        else None
    )
    return attempt_count, next_eligible_at, failure_class


def _validate_mapping_identity(
    mapping: Mapping[str, Any],
) -> tuple[str, str, str]:
    mapping_id = _normalize_text(mapping.get("id"))
    classroom_id = _normalize_text(mapping.get("classroom_id"))
    activity_key = _normalize_text(mapping.get("backend_live_activity_key"))
    if (
        not mapping_id
        or not classroom_id
        or _normalize_text(mapping.get("provider_name")) != PROVIDER_NAME
        or not _normalize_text(mapping.get("provider_room_id"))
        or not _normalize_text(mapping.get("idempotency_key"))
    ):
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_mapping_identity_incomplete"
        )
    gathering_id = _parse_gathering_id(
        classroom_id=classroom_id,
        activity_key=activity_key,
    )
    expected_room_name = _expected_room_name(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
    )
    if _normalize_text(mapping.get("provider_room_name")) != expected_room_name:
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_mapping_name_mismatch"
        )
    return classroom_id, gathering_id, expected_room_name


def _canonical_lifecycle(
    *,
    schedule: Mapping[str, Any] | None,
    sessions: list[Mapping[str, Any]],
) -> str:
    if schedule is None:
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_canonical_schedule_missing"
        )
    if len(sessions) != 1:
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_canonical_session_ambiguous"
        )
    lifecycle_status = _normalize_text(sessions[0].get("lifecycle_status"))
    if lifecycle_status not in {"draft", "scheduled", "live", "ended", "cancelled"}:
        raise ProviderRoomReconciliationIntegrityError(
            "provider_room_canonical_lifecycle_invalid"
        )
    return lifecycle_status


async def _append_failure_outcome(
    *,
    conn: Any,
    mapping: Mapping[str, Any],
    metadata: dict[str, Any],
    classification: ProviderRoomFailureClassification,
    provider_operation: ProviderOperation,
) -> None:
    failure_scope = (
        "room_mapping"
        if classification.failure_class == "integrity_invalid"
        else "transport"
    )
    failure = await room_mapping_repo.append_room_lifecycle_failure_evidence(
        provider_name=PROVIDER_NAME,
        room_mapping_id=str(mapping["id"]),
        failure_scope=failure_scope,
        failure_status=(
            "retryable"
            if classification.failure_class == "retryable"
            else "failed_closed"
        ),
        failure_code=classification.reason_code,
        evidence_metadata=metadata,
        conn=conn,
    )
    cleanup = None
    if provider_operation == "delete_room":
        cleanup = await room_mapping_repo.append_room_cleanup_evidence(
            provider_name=PROVIDER_NAME,
            room_mapping_id=str(mapping["id"]),
            failure_evidence_id=str(failure["id"]),
            cleanup_status="failed_closed",
            reason_code=classification.reason_code,
            evidence_metadata=metadata,
            conn=conn,
        )
    await room_mapping_repo.append_mapping_audit_event(
        provider_name=PROVIDER_NAME,
        room_mapping_id=str(mapping["id"]),
        audit_event_type=(
            "retry_state_changed"
            if classification.failure_class == "retryable"
            else "failure_state_changed"
        ),
        failure_evidence_id=str(failure["id"]),
        cleanup_evidence_id=str(cleanup["id"]) if cleanup else None,
        audit_metadata=metadata,
        conn=conn,
    )


async def _append_success_outcome(
    *,
    conn: Any,
    mapping: Mapping[str, Any],
    metadata: dict[str, Any],
    provider_operation: ProviderOperation,
    provider_reference_id: str | None,
) -> None:
    runtime_evidence_id = None
    cleanup_evidence_id = None
    if provider_operation == "create_room":
        runtime = await room_mapping_repo.append_room_lifecycle_runtime_evidence(
            provider_name=PROVIDER_NAME,
            room_mapping_id=str(mapping["id"]),
            evidence_status="accepted",
            evidence_hash=_sha256(provider_reference_id)
            if provider_reference_id
            else None,
            evidence_metadata=metadata,
            conn=conn,
        )
        runtime_evidence_id = str(runtime["id"])
    elif provider_operation == "delete_room":
        cleanup = await room_mapping_repo.append_room_cleanup_evidence(
            provider_name=PROVIDER_NAME,
            room_mapping_id=str(mapping["id"]),
            cleanup_status="cleaned_up",
            reason_code=str(metadata["reason_code"]),
            evidence_metadata=metadata,
            conn=conn,
        )
        cleanup_evidence_id = str(cleanup["id"])
    await room_mapping_repo.append_mapping_audit_event(
        provider_name=PROVIDER_NAME,
        room_mapping_id=str(mapping["id"]),
        audit_event_type=(
            "cleanup_state_changed"
            if provider_operation == "delete_room"
            else "provider_evidence_persisted"
        ),
        runtime_evidence_id=runtime_evidence_id,
        cleanup_evidence_id=cleanup_evidence_id,
        audit_metadata=metadata,
        conn=conn,
    )


class ProviderRoomReconciliationService:
    """Bounded LC-02B provider/mapping repair with no lifecycle write authority."""

    def __init__(
        self,
        *,
        policy: ProviderRoomReconciliationPolicy | None = None,
        create_room: CreateRoom | None = None,
        delete_room: DeleteRoom | None = None,
    ) -> None:
        self.policy = policy or ProviderRoomReconciliationPolicy()
        self._create_room = create_room
        self._delete_room = delete_room

    async def reconcile_batch(
        self,
        *,
        limit: int | None = None,
        evaluated_at: datetime | None = None,
    ) -> ProviderRoomReconciliationSummary:
        batch_limit = self.policy.batch_size if limit is None else int(limit)
        if not 1 <= batch_limit <= 100:
            raise ValueError("provider_room_reconciliation_limit_invalid")
        now = _as_aware_utc(evaluated_at or _utc_now())
        candidates = await room_mapping_repo.list_room_mapping_reconciliation_candidates(
            provider_name=PROVIDER_NAME,
            limit=batch_limit,
            eligible_at=now,
        )
        results: list[ProviderRoomReconciliationResult] = []
        for candidate in candidates:
            result = await self.reconcile_candidate(candidate, evaluated_at=now)
            results.append(result)
            _emit_result(result)

        outcome_counts = Counter(result.outcome for result in results)
        candidate_counts = Counter(result.candidate_class for result in results)
        skipped_count = sum(
            1
            for result in results
            if result.outcome in {"deferred", "stale", "operator_review_retained"}
        )
        return ProviderRoomReconciliationSummary(
            provider_name=PROVIDER_NAME,
            discovered_count=len(candidates),
            processed_count=len(results) - skipped_count,
            skipped_count=skipped_count,
            outcome_counts=dict(outcome_counts),
            candidate_counts=dict(candidate_counts),
            results=tuple(results),
        )

    async def reconcile_candidate(
        self,
        candidate: Mapping[str, Any],
        *,
        evaluated_at: datetime | None = None,
    ) -> ProviderRoomReconciliationResult:
        now = _as_aware_utc(evaluated_at or _utc_now())
        candidate_mapping_id = _normalize_text(candidate.get("id"))
        classroom_id = _normalize_text(candidate.get("classroom_id"))
        gathering_id: str | None = None
        expected_room_name: str | None = None

        try:
            classroom_id, gathering_id, expected_room_name = _validate_mapping_identity(
                candidate
            )
        except ProviderRoomReconciliationIntegrityError:
            pass

        async with pool.connection() as conn:  # type: ignore[attr-defined]
            try:
                locked_schedule = None
                if gathering_id is not None:
                    locked_schedule = await classrooms_repo.get_schedule_by_id_for_update(
                        classroom_id=classroom_id,
                        schedule_id=gathering_id,
                        conn=conn,
                    )
                    await classrooms_repo.list_session_evidence_for_schedule_for_update(
                        classroom_id=classroom_id,
                        schedule_id=gathering_id,
                        conn=conn,
                    )
                if locked_schedule is None and classroom_id:
                    await classrooms_repo.get_classroom_by_id_for_update(
                        classroom_id,
                        conn=conn,
                    )

                mapping = await room_mapping_repo.lock_room_mapping_for_reconciliation(
                    provider_name=PROVIDER_NAME,
                    room_mapping_id=candidate_mapping_id,
                    conn=conn,
                )
                if mapping is None:
                    await conn.rollback()
                    return ProviderRoomReconciliationResult(
                        room_mapping_id=candidate_mapping_id,
                        candidate_class="stale",
                        outcome="stale",
                        reason_code="provider_room_reconciliation_candidate_stale",
                        mapping_status_before=None,
                        mapping_status_after=None,
                    )

                mapping_status = _normalize_text(mapping.get("mapping_status"))
                try:
                    classroom_id, gathering_id, expected_room_name = (
                        _validate_mapping_identity(mapping)
                    )
                except ProviderRoomReconciliationIntegrityError as exc:
                    result = await self._record_pre_provider_failure(
                        conn=conn,
                        mapping=mapping,
                        classroom_id=classroom_id,
                        gathering_id=gathering_id,
                        expected_room_name=expected_room_name,
                        candidate_class="mapping_identity_invalid",
                        exc=exc,
                        mapping_status=mapping_status,
                        now=now,
                    )
                    await conn.commit()
                    return result

                # Canonical reread occurs only after both canonical and mapping locks.
                schedule = await classrooms_repo.get_schedule_by_id_for_update(
                    classroom_id=classroom_id,
                    schedule_id=gathering_id,
                    conn=conn,
                )
                sessions = (
                    await classrooms_repo.list_session_evidence_for_schedule_for_update(
                        classroom_id=classroom_id,
                        schedule_id=gathering_id,
                        conn=conn,
                    )
                )
                try:
                    canonical_lifecycle = _canonical_lifecycle(
                        schedule=schedule,
                        sessions=sessions,
                    )
                except ProviderRoomReconciliationIntegrityError as exc:
                    result = await self._record_pre_provider_failure(
                        conn=conn,
                        mapping=mapping,
                        classroom_id=classroom_id,
                        gathering_id=gathering_id,
                        expected_room_name=expected_room_name,
                        candidate_class="canonical_identity_invalid",
                        exc=exc,
                        mapping_status=mapping_status,
                        now=now,
                    )
                    await conn.commit()
                    return result

                prior_state = (
                    await room_mapping_repo.read_room_mapping_reconciliation_state(
                        provider_name=PROVIDER_NAME,
                        room_mapping_id=str(mapping["id"]),
                        conn=conn,
                    )
                )
                prior_attempt_count, next_eligible_at, prior_failure_class = (
                    _prior_attempt_state(prior_state)
                )
                if next_eligible_at is not None and now < next_eligible_at:
                    await conn.rollback()
                    return ProviderRoomReconciliationResult(
                        room_mapping_id=str(mapping["id"]),
                        candidate_class=self._candidate_class(
                            mapping_status=mapping_status,
                            canonical_lifecycle=canonical_lifecycle,
                            horizon_satisfied=False,
                        ),
                        outcome="deferred",
                        reason_code="provider_room_reconciliation_not_yet_eligible",
                        mapping_status_before=mapping_status,
                        mapping_status_after=mapping_status,
                        failure_class=prior_failure_class,
                        attempt_number=prior_attempt_count,
                        next_eligible_at=next_eligible_at,
                    )
                if prior_failure_class in {
                    "permanent",
                    "integrity_invalid",
                    "operator_review",
                    "exhausted",
                }:
                    await conn.rollback()
                    return ProviderRoomReconciliationResult(
                        room_mapping_id=str(mapping["id"]),
                        candidate_class=self._candidate_class(
                            mapping_status=mapping_status,
                            canonical_lifecycle=canonical_lifecycle,
                            horizon_satisfied=False,
                        ),
                        outcome="operator_review_retained",
                        reason_code="provider_room_reconciliation_operator_review_retained",
                        mapping_status_before=mapping_status,
                        mapping_status_after=mapping_status,
                        failure_class=prior_failure_class,
                        attempt_number=prior_attempt_count,
                    )

                if canonical_lifecycle == "live" and mapping_status == "active":
                    result = await self._reconcile_create(
                        conn=conn,
                        mapping=mapping,
                        classroom_id=classroom_id,
                        gathering_id=gathering_id,
                        expected_room_name=expected_room_name,
                        prior_attempt_count=prior_attempt_count,
                        now=now,
                    )
                elif canonical_lifecycle in {"ended", "cancelled"}:
                    result = await self._reconcile_terminal_cleanup(
                        conn=conn,
                        mapping=mapping,
                        classroom_id=classroom_id,
                        gathering_id=gathering_id,
                        expected_room_name=expected_room_name,
                        mapping_status=mapping_status,
                        prior_attempt_count=prior_attempt_count,
                        now=now,
                    )
                else:
                    mismatch = ProviderRoomReconciliationIntegrityError(
                        "provider_room_canonical_mapping_state_conflict"
                    )
                    result = await self._record_pre_provider_failure(
                        conn=conn,
                        mapping=mapping,
                        classroom_id=classroom_id,
                        gathering_id=gathering_id,
                        expected_room_name=expected_room_name,
                        candidate_class="canonical_nonterminal_mismatch",
                        exc=mismatch,
                        mapping_status=mapping_status,
                        now=now,
                    )
                await conn.commit()
                return result
            except Exception:
                await conn.rollback()
                raise

    @staticmethod
    def _candidate_class(
        *,
        mapping_status: str,
        canonical_lifecycle: str,
        horizon_satisfied: bool,
    ) -> CandidateClass:
        if canonical_lifecycle == "live" and mapping_status == "active":
            return "active_live_transport"
        if canonical_lifecycle in {"ended", "cancelled"}:
            if mapping_status == "active":
                return "legacy_terminal_cleanup"
            if mapping_status == "ending":
                return (
                    "ending_final_cleanup"
                    if horizon_satisfied
                    else "ending_token_horizon"
                )
        return "canonical_nonterminal_mismatch"

    async def _record_pre_provider_failure(
        self,
        *,
        conn: Any,
        mapping: Mapping[str, Any],
        classroom_id: str,
        gathering_id: str | None,
        expected_room_name: str | None,
        candidate_class: CandidateClass,
        exc: BaseException,
        mapping_status: str,
        now: datetime,
    ) -> ProviderRoomReconciliationResult:
        classification = classify_provider_room_reconciliation_failure(
            exc,
            attempt_number=1,
            evaluated_at=now,
            policy=self.policy,
        )
        metadata = _safe_metadata(
            result="failed_closed",
            reason_code=classification.reason_code,
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            candidate_class=candidate_class,
            provider_operation="none",
            expected_room_name=expected_room_name,
            failure_class=classification.failure_class,
            attempt_count=classification.attempt_number,
        )
        await _append_failure_outcome(
            conn=conn,
            mapping=mapping,
            metadata=metadata,
            classification=classification,
            provider_operation="none",
        )
        return ProviderRoomReconciliationResult(
            room_mapping_id=str(mapping["id"]),
            candidate_class=candidate_class,
            outcome="failed_closed",
            reason_code=classification.reason_code,
            mapping_status_before=mapping_status,
            mapping_status_after=mapping_status,
            failure_class=classification.failure_class,
            attempt_number=classification.attempt_number,
        )

    async def _reconcile_create(
        self,
        *,
        conn: Any,
        mapping: Mapping[str, Any],
        classroom_id: str,
        gathering_id: str,
        expected_room_name: str,
        prior_attempt_count: int,
        now: datetime,
    ) -> ProviderRoomReconciliationResult:
        candidate_class: CandidateClass = "active_live_transport"
        operation: ProviderOperation = "create_room"
        attempt_number = prior_attempt_count + 1
        create_room = self._create_room or livekit.create_room
        try:
            provider_result = await create_room(
                expected_room_name,
                metadata={
                    "authority_id": AUTHORITY_ID,
                    "reconciliation_service": SERVICE_NAME,
                    "classroom_id": classroom_id,
                    "gathering_id": gathering_id,
                },
            )
            if (
                _normalize_text(provider_result.provider_room_name)
                != expected_room_name
                or not _normalize_text(provider_result.provider_room_id)
            ):
                raise ProviderRoomReconciliationIntegrityError(
                    "provider_room_create_identity_mismatch"
                )
        except Exception as exc:
            return await self._record_provider_failure(
                conn=conn,
                mapping=mapping,
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                expected_room_name=expected_room_name,
                candidate_class=candidate_class,
                operation=operation,
                exc=exc,
                mapping_status="active",
                attempt_number=attempt_number,
                now=now,
            )

        reason_code = (
            "provider_room_reconciliation_create_reused"
            if provider_result.reused
            else "provider_room_reconciliation_create_succeeded"
        )
        metadata = _safe_metadata(
            result="accepted",
            reason_code=reason_code,
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            candidate_class=candidate_class,
            provider_operation=operation,
            expected_room_name=expected_room_name,
        )
        updated = await room_mapping_repo.compare_and_set_room_mapping_status(
            provider_name=PROVIDER_NAME,
            room_mapping_id=str(mapping["id"]),
            expected_status="active",
            target_status="active",
            evidence_metadata=metadata,
            conn=conn,
        )
        if updated is None:
            return await self._record_cas_lost_after_provider(
                conn=conn,
                mapping=mapping,
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                expected_room_name=expected_room_name,
                candidate_class=candidate_class,
                operation=operation,
                mapping_status="active",
            )
        await _append_success_outcome(
            conn=conn,
            mapping=mapping,
            metadata=metadata,
            provider_operation=operation,
            provider_reference_id=provider_result.provider_room_id,
        )
        return ProviderRoomReconciliationResult(
            room_mapping_id=str(mapping["id"]),
            candidate_class=candidate_class,
            outcome="succeeded",
            reason_code=reason_code,
            mapping_status_before="active",
            mapping_status_after="active",
            provider_operation=operation,
            provider_effect_observed=True,
        )

    async def _reconcile_terminal_cleanup(
        self,
        *,
        conn: Any,
        mapping: Mapping[str, Any],
        classroom_id: str,
        gathering_id: str,
        expected_room_name: str,
        mapping_status: str,
        prior_attempt_count: int,
        now: datetime,
    ) -> ProviderRoomReconciliationResult:
        token_horizon = await provider_token_repo.read_room_mapping_token_horizon(
            room_mapping_id=str(mapping["id"]),
            provider_name=PROVIDER_NAME,
            maximum_token_ttl_seconds=(
                provider_token_service.PROVIDER_TOKEN_TTL_SECONDS
            ),
            evaluated_at=now,
            conn=conn,
        )
        if token_horizon["status"] == "operator_review":
            return await self._record_pre_provider_failure(
                conn=conn,
                mapping=mapping,
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                expected_room_name=expected_room_name,
                candidate_class="ending_token_horizon",
                exc=livekit.LiveKitRESTError(
                    str(token_horizon["reason_code"]),
                    failure_class="operator_review",
                ),
                mapping_status=mapping_status,
                now=now,
            )

        horizon_satisfied = bool(token_horizon["horizon_satisfied"])
        candidate_class = self._candidate_class(
            mapping_status=mapping_status,
            canonical_lifecycle="ended",
            horizon_satisfied=horizon_satisfied,
        )
        operation: ProviderOperation = "delete_room"
        attempt_number = prior_attempt_count + 1
        delete_room = self._delete_room or livekit.end_room
        try:
            provider_result = await delete_room(
                expected_room_name,
                reason="provider_room_reconciliation_cleanup",
            )
            if _normalize_text(provider_result.provider_room_name) != expected_room_name:
                raise ProviderRoomReconciliationIntegrityError(
                    "provider_room_delete_identity_mismatch"
                )
        except Exception as exc:
            return await self._record_provider_failure(
                conn=conn,
                mapping=mapping,
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                expected_room_name=expected_room_name,
                candidate_class=candidate_class,
                operation=operation,
                exc=exc,
                mapping_status=mapping_status,
                attempt_number=attempt_number,
                now=now,
                token_horizon=token_horizon,
            )

        target_status = mapping_status
        if mapping_status == "active":
            target_status = "ending"
        elif mapping_status == "ending" and horizon_satisfied:
            target_status = "ended"
        reason_code = (
            "provider_room_reconciliation_delete_not_found"
            if provider_result.already_closed
            else "provider_room_reconciliation_delete_succeeded"
        )
        next_eligible_at = (
            token_horizon.get("maximum_token_expires_at")
            if target_status == "ending" and not horizon_satisfied
            else None
        )
        metadata = _safe_metadata(
            result="accepted",
            reason_code=reason_code,
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            candidate_class=candidate_class,
            provider_operation=operation,
            expected_room_name=expected_room_name,
            next_eligible_at=next_eligible_at,
            token_horizon=token_horizon,
        )
        updated = await room_mapping_repo.compare_and_set_room_mapping_status(
            provider_name=PROVIDER_NAME,
            room_mapping_id=str(mapping["id"]),
            expected_status=mapping_status,
            target_status=target_status,
            evidence_metadata=metadata,
            conn=conn,
        )
        if updated is None:
            return await self._record_cas_lost_after_provider(
                conn=conn,
                mapping=mapping,
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                expected_room_name=expected_room_name,
                candidate_class=candidate_class,
                operation=operation,
                mapping_status=mapping_status,
            )
        await _append_success_outcome(
            conn=conn,
            mapping=mapping,
            metadata=metadata,
            provider_operation=operation,
            provider_reference_id=None,
        )
        return ProviderRoomReconciliationResult(
            room_mapping_id=str(mapping["id"]),
            candidate_class=candidate_class,
            outcome=(
                "completed"
                if target_status == "ended"
                else "horizon_pending"
                if target_status == "ending" and not horizon_satisfied
                else "succeeded"
            ),
            reason_code=reason_code,
            mapping_status_before=mapping_status,
            mapping_status_after=target_status,
            provider_operation=operation,
            provider_effect_observed=True,
            next_eligible_at=next_eligible_at,
        )

    async def _record_provider_failure(
        self,
        *,
        conn: Any,
        mapping: Mapping[str, Any],
        classroom_id: str,
        gathering_id: str,
        expected_room_name: str,
        candidate_class: CandidateClass,
        operation: ProviderOperation,
        exc: BaseException,
        mapping_status: str,
        attempt_number: int,
        now: datetime,
        token_horizon: Mapping[str, Any] | None = None,
    ) -> ProviderRoomReconciliationResult:
        classification = classify_provider_room_reconciliation_failure(
            exc,
            attempt_number=attempt_number,
            evaluated_at=now,
            policy=self.policy,
        )
        target_status = mapping_status
        if operation == "delete_room" and classification.failure_class in {
            "permanent",
            "exhausted",
        }:
            target_status = "failed"
        metadata = _safe_metadata(
            result="failed_closed",
            reason_code=classification.reason_code,
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            candidate_class=candidate_class,
            provider_operation=operation,
            expected_room_name=expected_room_name,
            failure_class=classification.failure_class,
            attempt_count=classification.attempt_number,
            next_eligible_at=classification.next_eligible_at,
            token_horizon=token_horizon,
        )
        updated = await room_mapping_repo.compare_and_set_room_mapping_status(
            provider_name=PROVIDER_NAME,
            room_mapping_id=str(mapping["id"]),
            expected_status=mapping_status,
            target_status=target_status,
            evidence_metadata=metadata,
            conn=conn,
        )
        if updated is None:
            classification = ProviderRoomFailureClassification(
                failure_class="integrity_invalid",
                reason_code="provider_room_mapping_cas_lost",
                attempt_number=classification.attempt_number,
            )
            target_status = mapping_status
            metadata = _safe_metadata(
                result="failed_closed",
                reason_code=classification.reason_code,
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                candidate_class=candidate_class,
                provider_operation=operation,
                expected_room_name=expected_room_name,
                failure_class=classification.failure_class,
                attempt_count=classification.attempt_number,
                token_horizon=token_horizon,
            )
        await _append_failure_outcome(
            conn=conn,
            mapping=mapping,
            metadata=metadata,
            classification=classification,
            provider_operation=operation,
        )
        return ProviderRoomReconciliationResult(
            room_mapping_id=str(mapping["id"]),
            candidate_class=candidate_class,
            outcome=(
                "retry_scheduled"
                if classification.failure_class == "retryable"
                else "failed_closed"
            ),
            reason_code=classification.reason_code,
            mapping_status_before=mapping_status,
            mapping_status_after=target_status,
            provider_operation=operation,
            failure_class=classification.failure_class,
            attempt_number=classification.attempt_number,
            next_eligible_at=classification.next_eligible_at,
        )

    async def _record_cas_lost_after_provider(
        self,
        *,
        conn: Any,
        mapping: Mapping[str, Any],
        classroom_id: str,
        gathering_id: str,
        expected_room_name: str,
        candidate_class: CandidateClass,
        operation: ProviderOperation,
        mapping_status: str,
    ) -> ProviderRoomReconciliationResult:
        classification = ProviderRoomFailureClassification(
            failure_class="integrity_invalid",
            reason_code="provider_room_mapping_cas_lost",
            attempt_number=1,
        )
        metadata = _safe_metadata(
            result="failed_closed",
            reason_code=classification.reason_code,
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            candidate_class=candidate_class,
            provider_operation=operation,
            expected_room_name=expected_room_name,
            failure_class=classification.failure_class,
            attempt_count=classification.attempt_number,
        )
        await _append_failure_outcome(
            conn=conn,
            mapping=mapping,
            metadata=metadata,
            classification=classification,
            provider_operation=operation,
        )
        return ProviderRoomReconciliationResult(
            room_mapping_id=str(mapping["id"]),
            candidate_class=candidate_class,
            outcome="failed_closed",
            reason_code=classification.reason_code,
            mapping_status_before=mapping_status,
            mapping_status_after=mapping_status,
            provider_operation=operation,
            provider_effect_observed=True,
            failure_class=classification.failure_class,
            attempt_number=classification.attempt_number,
        )


async def reconcile_provider_room_mappings(
    *,
    limit: int = 25,
    evaluated_at: datetime | None = None,
    policy: ProviderRoomReconciliationPolicy | None = None,
) -> ProviderRoomReconciliationSummary:
    """Run one explicitly invoked finite LC-02B service pass; no worker is started."""

    service = ProviderRoomReconciliationService(policy=policy)
    return await service.reconcile_batch(limit=limit, evaluated_at=evaluated_at)


async def read_provider_room_reconciliation_operational_summary(
) -> ProviderRoomReconciliationOperationalSummary:
    counts = await room_mapping_repo.read_provider_room_reconciliation_operational_counts(
        provider_name=PROVIDER_NAME
    )
    raw_failure_class = _normalize_text(counts.get("last_safe_failure_class"))
    failure_class: FailureClass | None = (
        raw_failure_class  # type: ignore[assignment]
        if raw_failure_class
        in {
            "retryable",
            "permanent",
            "integrity_invalid",
            "operator_review",
            "exhausted",
        }
        else None
    )
    return ProviderRoomReconciliationOperationalSummary(
        provider_name=PROVIDER_NAME,
        active_count=int(counts.get("active_count") or 0),
        ending_count=int(counts.get("ending_count") or 0),
        ended_count=int(counts.get("ended_count") or 0),
        failed_count=int(counts.get("failed_count") or 0),
        oldest_candidate_at=counts.get("oldest_candidate_at"),
        last_safe_failure_class=failure_class,
    )
