
from __future__ import annotations

from collections import Counter, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from types import MappingProxyType
from typing import Literal


MEDIA_POLICY_VERSION = "recording_media_operational_policy_v1"
MEDIA_PLAYBACK_PROFILE = "recording_replay_hls_v1"
CORRELATION_FINGERPRINT_PREFIX = "corr_v1_"
MAX_SAFE_COUNT = 100_000
MAX_EVENT_BUFFER_CAPACITY = 10_000
MAX_DIMENSION_DEPTH = 4
MAX_DIMENSION_ITEMS = 32
MAX_DIMENSION_SEQUENCE_ITEMS = 16
MAX_METRIC_COUNT = (1 << 63) - 1

UnsafeFieldPolicy = Literal["omit", "reject"]

_EVENT_TYPES = frozenset(
    {
        "intake_receipt",
        "intake_result",
        "identity",
        "lineage",
        "ingest",
        "processing_attempt",
        "processing_result",
        "output_summary",
        "validation",
        "delivery_readiness",
        "ready",
        "failure",
        "retry",
        "reconciliation",
        "deletion",
        "worker_lifecycle",
        "worker_boundary",
        "worker_terminal",
    }
)
_INTAKE_EVENT_TYPES = frozenset({"intake_receipt", "intake_result"})
_WORKER_EVENT_TYPES = frozenset(
    {"worker_lifecycle", "worker_boundary", "worker_terminal"}
)
_SCOPES = frozenset({"pre_media_intake", "media", "worker"})
_CANONICAL_STATES = frozenset(
    {
        "intake_requested",
        "intake_rejected",
        "ingesting",
        "processing",
        "validating",
        "ready",
        "failed",
        "reconciliation_required",
        "deleted",
    }
)
_RESULTS = frozenset(
    {
        "received",
        "accepted",
        "rejected",
        "started",
        "completed",
        "failed",
        "retryable",
        "reconciliation_required",
        "deleted",
        "duplicate",
        "not_required",
        "permitted",
        "denied",
        "expired",
        "unsatisfiable",
        "interrupted",
        "no_work",
        "unknown",
    }
)
_REASON_CLASSES = frozenset(
    {
        "eligible",
        "ineligible",
        "exact_duplicate",
        "concurrent_duplicate",
        "conflict",
        "missing_evidence",
        "stale_evidence",
        "invalid_evidence",
        "temporarily_unavailable",
        "attempt_closed",
        "attempt_unknown",
        "validation_invalid",
        "delivery_not_ready",
        "retention_or_reference_blocked",
        "authorized_deletion",
        "not_applicable",
        "unknown",
    }
)
_DUPLICATE_STATUSES = frozenset(
    {"new", "exact_duplicate", "concurrent_duplicate", "not_applicable"}
)
_RETRY_STATUSES = frozenset(
    {
        "not_applicable",
        "permitted",
        "authorized",
        "started",
        "closed",
        "superseded",
        "exhausted",
        "unknown",
    }
)
_TERMINAL_OUTCOMES = frozenset(
    {
        "nonterminal",
        "conditionally_terminal",
        "successful_media_completion",
        "deletion_terminal",
        "worker_succeeded",
        "worker_failed",
        "worker_no_work",
        "worker_cancelled",
        "unknown",
    }
)
_PROCESSING_MODES = frozenset(
    {"copy_remux", "encode_transcode", "not_selected", "unknown"}
)
_ATTEMPT_STATUSES = frozenset(
    {
        "authorized",
        "started",
        "closed",
        "succeeded",
        "failed",
        "superseded",
        "exhausted",
        "unknown",
    }
)
_SOURCE_CAPABILITIES = frozenset(
    {"supported_direct", "supported_transcode", "unsupported", "unknown"}
)
_WORKER_STATES = frozenset(
    {
        "poll_started",
        "no_work",
        "claimed",
        "started",
        "completed",
        "failed",
        "cancelled",
        "stopped",
    }
)
_EARLIEST_BOUNDARIES = frozenset(
    {
        "artifact_request",
        "media_intake",
        "media_identity",
        "media_lineage",
        "media_ingest",
        "media_processing",
        "media_validation",
        "media_delivery_readiness",
        "media_lifecycle",
        "worker_execution",
        "storage_substrate",
        "unknown",
    }
)
_SAFE_GATE_RESULTS = frozenset(
    {
        "accepted",
        "rejected",
        "failed",
        "not_required",
        "retryable",
        "reconciliation_required",
        "unknown",
        "permitted",
        "denied",
        "expired",
        "unsatisfiable",
        "interrupted",
        "started",
        "completed",
    }
)
_SAFE_ENUM_VALUES = frozenset().union(
    _CANONICAL_STATES,
    _RESULTS,
    _REASON_CLASSES,
    _DUPLICATE_STATUSES,
    _RETRY_STATUSES,
    _TERMINAL_OUTCOMES,
    _PROCESSING_MODES,
    _ATTEMPT_STATUSES,
    _SOURCE_CAPABILITIES,
    _WORKER_STATES,
    _EARLIEST_BOUNDARIES,
    _SAFE_GATE_RESULTS,
    {
        MEDIA_POLICY_VERSION,
        MEDIA_PLAYBACK_PROFILE,
        "pre_media_intake",
        "media",
        "worker",
        "entry_only",
        "entry_and_media_playlist",
        "manifest",
        "playlist",
        "segment",
        "variant",
        "present",
        "absent",
        "stale",
        "ambiguous",
        "enforced",
    },
)
_SAFE_CONTAINER_KEYS = frozenset(
    {
        "gate_results",
        "classifications",
        "counts",
        "timings",
    }
)
_SAFE_ENUM_KEYS = frozenset(
    {
        "result",
        "classification",
        "scope",
        "state",
        "prior_state",
        "resulting_state",
        "reason_class",
        "duplicate_status",
        "retry_status",
        "terminal_outcome",
        "processing_mode",
        "attempt_status",
        "source_capability",
        "worker_state",
        "earliest_boundary",
        "policy_version",
        "playback_profile",
        "manifest_result",
        "playlist_result",
        "segment_result",
        "variant_result",
        "integrity_result",
        "timeline_result",
        "playback_result",
        "representation_result",
        "delivery_result",
        "authorization_result",
        "storage_resolution_result",
        "byte_delivery_result",
        "fail_closed_result",
        "range_result",
        "range_readiness_applicability",
        "download_readiness_applicability",
        "access_input_result",
        "streaming_protocol_result",
        "traversal_classification",
    }
)
_SAFE_COUNT_KEYS = frozenset(
    {
        "manifest_count",
        "playlist_count",
        "segment_count",
        "variant_count",
        "required_member_count",
        "attempt_count",
        "duplicate_count",
        "failure_count",
        "reconciliation_count",
        "omitted_field_count",
    }
)
_SAFE_TIMESTAMP_KEYS = frozenset(
    {
        "observed_at",
        "started_at",
        "closed_at",
        "decision_at",
        "terminal_at",
    }
)
_SAFE_FINGERPRINT_KEYS = frozenset(
    {
        "correlation_fingerprint",
        "intake_correlation_fingerprint",
        "media_correlation_fingerprint",
        "lineage_correlation_fingerprint",
        "attempt_correlation_fingerprint",
        "output_family_correlation_fingerprint",
        "parent_correlation_fingerprint",
    }
)


class RecordingMediaObservabilityError(ValueError):
    """Privacy-safe rejection; the exception never echoes input data."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True)
class RecordingMediaOutputCounts:
    manifest_count: int | None = None
    playlist_count: int | None = None
    segment_count: int | None = None
    variant_count: int | None = None
    required_member_count: int | None = None

    def validate(self) -> None:
        values = self.to_mapping()
        if not values:
            raise RecordingMediaObservabilityError(
                "recording_media_observability_output_counts_missing"
            )
        for value in values.values():
            if not _is_safe_count(value):
                raise RecordingMediaObservabilityError(
                    "recording_media_observability_output_count_invalid"
                )

    def to_mapping(self) -> dict[str, int]:
        return {
            key: value
            for key, value in (
                ("manifest_count", self.manifest_count),
                ("playlist_count", self.playlist_count),
                ("segment_count", self.segment_count),
                ("variant_count", self.variant_count),
                ("required_member_count", self.required_member_count),
            )
            if value is not None
        }


@dataclass(frozen=True, slots=True)
class RecordingMediaObservation:
    event_type: str
    scope: str
    result: str
    observed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    correlation_fingerprint: str | None = None
    prior_state: str | None = None
    resulting_state: str | None = None
    reason_class: str | None = None
    duplicate_status: str | None = None
    retry_status: str | None = None
    terminal_outcome: str | None = None
    processing_mode: str | None = None
    attempt_status: str | None = None
    source_capability: str | None = None
    worker_state: str | None = None
    earliest_boundary: str | None = None
    output_counts: RecordingMediaOutputCounts | None = None
    dimensions: Mapping[str, object] = field(
        default_factory=dict,
        repr=False,
        compare=False,
    )


@dataclass(frozen=True, slots=True)
class SafeRecordingMediaEvent:
    event_type: str
    scope: str
    result: str
    observed_at: datetime
    correlation_fingerprint: str | None
    prior_state: str | None
    resulting_state: str | None
    reason_class: str | None
    duplicate_status: str | None
    retry_status: str | None
    terminal_outcome: str | None
    processing_mode: str | None
    attempt_status: str | None
    source_capability: str | None
    worker_state: str | None
    earliest_boundary: str | None
    output_counts: Mapping[str, int]
    dimensions: Mapping[str, object]
    omitted_field_count: int
    policy_version: str = MEDIA_POLICY_VERSION
    playback_profile: str = MEDIA_PLAYBACK_PROFILE
    authoritative: Literal[False] = False

    def to_mapping(self) -> dict[str, object]:
        result: dict[str, object] = {
            "event_type": self.event_type,
            "scope": self.scope,
            "result": self.result,
            "observed_at": _iso(self.observed_at),
            "policy_version": self.policy_version,
            "playback_profile": self.playback_profile,
            "authoritative": self.authoritative,
            "output_counts": dict(self.output_counts),
            "dimensions": _mutable_copy(self.dimensions),
            "omitted_field_count": self.omitted_field_count,
        }
        optional = {
            "correlation_fingerprint": self.correlation_fingerprint,
            "prior_state": self.prior_state,
            "resulting_state": self.resulting_state,
            "reason_class": self.reason_class,
            "duplicate_status": self.duplicate_status,
            "retry_status": self.retry_status,
            "terminal_outcome": self.terminal_outcome,
            "processing_mode": self.processing_mode,
            "attempt_status": self.attempt_status,
            "source_capability": self.source_capability,
            "worker_state": self.worker_state,
            "earliest_boundary": self.earliest_boundary,
        }
        result.update(
            {key: value for key, value in optional.items() if value is not None}
        )
        return result


@dataclass(frozen=True, slots=True)
class RecordingMediaMetricsSnapshot:
    event_counts: Mapping[str, int]
    result_counts: Mapping[str, int]
    worker_state_counts: Mapping[str, int]
    earliest_boundary_counts: Mapping[str, int]
    terminal_outcome_counts: Mapping[str, int]
    output_count_totals: Mapping[str, int]
    latest_observed_at: Mapping[str, str]
    unsafe_fields_omitted_count: int
    events_evicted_count: int
    authoritative: Literal[False] = False

    def to_mapping(self) -> dict[str, object]:
        return {
            "event_counts": dict(self.event_counts),
            "result_counts": dict(self.result_counts),
            "worker_state_counts": dict(self.worker_state_counts),
            "earliest_boundary_counts": dict(self.earliest_boundary_counts),
            "terminal_outcome_counts": dict(self.terminal_outcome_counts),
            "output_count_totals": dict(self.output_count_totals),
            "latest_observed_at": dict(self.latest_observed_at),
            "unsafe_fields_omitted_count": self.unsafe_fields_omitted_count,
            "events_evicted_count": self.events_evicted_count,
            "authoritative": self.authoritative,
        }


class RecordingMediaObservabilityMetrics:
    """In-memory aggregate evidence; it is never a lifecycle source of truth."""

    def __init__(self) -> None:
        self._event_counts: Counter[str] = Counter()
        self._result_counts: Counter[str] = Counter()
        self._worker_state_counts: Counter[str] = Counter()
        self._earliest_boundary_counts: Counter[str] = Counter()
        self._terminal_outcome_counts: Counter[str] = Counter()
        self._output_count_totals: Counter[str] = Counter()
        self._latest_observed_at: dict[str, datetime] = {}
        self._unsafe_fields_omitted_count = 0
        self._events_evicted_count = 0
        self._lock = Lock()

    def observe(self, event: SafeRecordingMediaEvent) -> None:
        with self._lock:
            _increment(self._event_counts, event.event_type)
            _increment(self._result_counts, event.result)
            if event.worker_state is not None:
                _increment(self._worker_state_counts, event.worker_state)
            if event.earliest_boundary is not None:
                _increment(self._earliest_boundary_counts, event.earliest_boundary)
            if event.terminal_outcome is not None:
                _increment(self._terminal_outcome_counts, event.terminal_outcome)
            for key, value in event.output_counts.items():
                self._output_count_totals[key] = min(
                    MAX_METRIC_COUNT,
                    self._output_count_totals[key] + value,
                )
            current = self._latest_observed_at.get(event.event_type)
            if current is None or event.observed_at > current:
                self._latest_observed_at[event.event_type] = event.observed_at
            self._unsafe_fields_omitted_count = min(
                MAX_METRIC_COUNT,
                self._unsafe_fields_omitted_count + event.omitted_field_count,
            )

    def record_eviction(self) -> None:
        with self._lock:
            self._events_evicted_count = min(
                MAX_METRIC_COUNT,
                self._events_evicted_count + 1,
            )

    def snapshot(self) -> RecordingMediaMetricsSnapshot:
        with self._lock:
            return RecordingMediaMetricsSnapshot(
                event_counts=_frozen_sorted_mapping(self._event_counts),
                result_counts=_frozen_sorted_mapping(self._result_counts),
                worker_state_counts=_frozen_sorted_mapping(self._worker_state_counts),
                earliest_boundary_counts=_frozen_sorted_mapping(
                    self._earliest_boundary_counts
                ),
                terminal_outcome_counts=_frozen_sorted_mapping(
                    self._terminal_outcome_counts
                ),
                output_count_totals=_frozen_sorted_mapping(self._output_count_totals),
                latest_observed_at=MappingProxyType(
                    {
                        key: _iso(value)
                        for key, value in sorted(self._latest_observed_at.items())
                    }
                ),
                unsafe_fields_omitted_count=self._unsafe_fields_omitted_count,
                events_evicted_count=self._events_evicted_count,
            )


class RecordingMediaObservabilityEmitter:
    """Bounded safe event buffer plus non-authoritative metrics projection."""

    def __init__(
        self,
        *,
        capacity: int = 1024,
        unsafe_field_policy: UnsafeFieldPolicy = "omit",
        metrics: RecordingMediaObservabilityMetrics | None = None,
    ) -> None:
        if (
            not isinstance(capacity, int)
            or isinstance(capacity, bool)
            or not (1 <= capacity <= MAX_EVENT_BUFFER_CAPACITY)
        ):
            raise RecordingMediaObservabilityError(
                "recording_media_observability_capacity_invalid"
            )
        if unsafe_field_policy not in {"omit", "reject"}:
            raise RecordingMediaObservabilityError(
                "recording_media_observability_unsafe_policy_invalid"
            )
        self._capacity = capacity
        self._unsafe_field_policy = unsafe_field_policy
        self._metrics = metrics or RecordingMediaObservabilityMetrics()
        self._events: deque[SafeRecordingMediaEvent] = deque(maxlen=capacity)
        self._lock = Lock()

    @property
    def metrics(self) -> RecordingMediaObservabilityMetrics:
        return self._metrics

    def emit(self, observation: RecordingMediaObservation) -> SafeRecordingMediaEvent:
        _validate_observation(observation)
        dimensions, omitted = _sanitize_dimensions(
            observation.dimensions,
            unsafe_field_policy=self._unsafe_field_policy,
        )
        output_counts = (
            observation.output_counts.to_mapping()
            if observation.output_counts is not None
            else {}
        )
        event = SafeRecordingMediaEvent(
            event_type=observation.event_type,
            scope=observation.scope,
            result=observation.result,
            observed_at=observation.observed_at.astimezone(timezone.utc),
            correlation_fingerprint=observation.correlation_fingerprint,
            prior_state=observation.prior_state,
            resulting_state=observation.resulting_state,
            reason_class=observation.reason_class,
            duplicate_status=observation.duplicate_status,
            retry_status=observation.retry_status,
            terminal_outcome=observation.terminal_outcome,
            processing_mode=observation.processing_mode,
            attempt_status=observation.attempt_status,
            source_capability=observation.source_capability,
            worker_state=observation.worker_state,
            earliest_boundary=observation.earliest_boundary,
            output_counts=MappingProxyType(output_counts),
            dimensions=dimensions,
            omitted_field_count=omitted,
        )
        with self._lock:
            evicted = len(self._events) == self._capacity
            self._events.append(event)
        if evicted:
            self._metrics.record_eviction()
        self._metrics.observe(event)
        return event

    def events(self) -> tuple[SafeRecordingMediaEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def clear_events(self) -> None:
        """Discard removable evidence without changing metrics or Media truth."""

        with self._lock:
            self._events.clear()


def _validate_observation(observation: RecordingMediaObservation) -> None:
    if not isinstance(observation, RecordingMediaObservation):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_observation_invalid"
        )
    if observation.event_type not in _EVENT_TYPES:
        raise RecordingMediaObservabilityError(
            "recording_media_observability_event_type_invalid"
        )
    if observation.scope not in _SCOPES:
        raise RecordingMediaObservabilityError(
            "recording_media_observability_scope_invalid"
        )
    expected_scope = (
        "pre_media_intake"
        if observation.event_type in _INTAKE_EVENT_TYPES
        else "worker"
        if observation.event_type in _WORKER_EVENT_TYPES
        else "media"
    )
    if observation.scope != expected_scope:
        raise RecordingMediaObservabilityError(
            "recording_media_observability_scope_event_conflict"
        )
    if observation.result not in _RESULTS:
        raise RecordingMediaObservabilityError(
            "recording_media_observability_result_invalid"
        )
    if observation.observed_at.tzinfo is None:
        raise RecordingMediaObservabilityError(
            "recording_media_observability_timestamp_timezone_missing"
        )
    if observation.correlation_fingerprint is not None and not (
        _is_correlation_fingerprint(observation.correlation_fingerprint)
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_correlation_fingerprint_invalid"
        )
    _validate_optional(observation.prior_state, _CANONICAL_STATES, "state")
    _validate_optional(observation.resulting_state, _CANONICAL_STATES, "state")
    _validate_optional(observation.reason_class, _REASON_CLASSES, "reason_class")
    _validate_optional(
        observation.duplicate_status,
        _DUPLICATE_STATUSES,
        "duplicate_status",
    )
    _validate_optional(observation.retry_status, _RETRY_STATUSES, "retry_status")
    _validate_optional(
        observation.terminal_outcome,
        _TERMINAL_OUTCOMES,
        "terminal_outcome",
    )
    _validate_optional(
        observation.processing_mode,
        _PROCESSING_MODES,
        "processing_mode",
    )
    _validate_optional(
        observation.attempt_status,
        _ATTEMPT_STATUSES,
        "attempt_status",
    )
    _validate_optional(
        observation.source_capability,
        _SOURCE_CAPABILITIES,
        "source_capability",
    )
    _validate_optional(observation.worker_state, _WORKER_STATES, "worker_state")
    _validate_optional(
        observation.earliest_boundary,
        _EARLIEST_BOUNDARIES,
        "earliest_boundary",
    )
    if observation.output_counts is not None:
        observation.output_counts.validate()
    if observation.event_type == "output_summary" and observation.output_counts is None:
        raise RecordingMediaObservabilityError(
            "recording_media_observability_output_counts_missing"
        )
    if observation.event_type == "processing_attempt" and (
        observation.attempt_status is None
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_attempt_status_missing"
        )
    if (
        observation.event_type == "worker_lifecycle"
        and observation.worker_state is None
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_worker_state_missing"
        )
    if observation.event_type == "worker_boundary" and (
        observation.earliest_boundary is None
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_earliest_boundary_missing"
        )
    if observation.event_type == "worker_terminal" and (
        observation.terminal_outcome is None
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_terminal_outcome_missing"
        )
    if observation.event_type in _WORKER_EVENT_TYPES and (
        observation.prior_state is not None or observation.resulting_state is not None
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_worker_canonical_state_forbidden"
        )
    if observation.event_type == "ready" and (
        observation.resulting_state != "ready"
        or observation.terminal_outcome != "successful_media_completion"
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_ready_classification_invalid"
        )
    if observation.event_type == "deletion" and (
        observation.resulting_state != "deleted"
        or observation.terminal_outcome != "deletion_terminal"
    ):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_deletion_classification_invalid"
        )


def _sanitize_dimensions(
    dimensions: Mapping[str, object],
    *,
    unsafe_field_policy: UnsafeFieldPolicy,
) -> tuple[Mapping[str, object], int]:
    if not isinstance(dimensions, Mapping):
        raise RecordingMediaObservabilityError(
            "recording_media_observability_dimensions_invalid"
        )
    sanitized, omitted = _sanitize_mapping(
        dimensions,
        unsafe_field_policy=unsafe_field_policy,
        depth=0,
    )
    return _freeze_mapping(sanitized), omitted


def _sanitize_mapping(
    value: Mapping[object, object],
    *,
    unsafe_field_policy: UnsafeFieldPolicy,
    depth: int,
) -> tuple[dict[str, object], int]:
    if depth > MAX_DIMENSION_DEPTH:
        _reject_or_continue(unsafe_field_policy)
        return {}, 1
    sanitized: dict[str, object] = {}
    omitted = 0
    for index, (raw_key, raw_value) in enumerate(value.items()):
        if index >= MAX_DIMENSION_ITEMS:
            _reject_or_continue(unsafe_field_policy)
            omitted = _bounded_omitted(omitted, 1)
            continue
        if not isinstance(raw_key, str) or raw_key not in (
            _SAFE_CONTAINER_KEYS
            | _SAFE_ENUM_KEYS
            | _SAFE_COUNT_KEYS
            | _SAFE_TIMESTAMP_KEYS
            | _SAFE_FINGERPRINT_KEYS
        ):
            _reject_or_continue(unsafe_field_policy)
            omitted = _bounded_omitted(omitted, 1)
            continue
        safe_value, nested_omitted, accepted = _sanitize_dimension_value(
            key=raw_key,
            value=raw_value,
            unsafe_field_policy=unsafe_field_policy,
            depth=depth,
        )
        omitted = _bounded_omitted(omitted, nested_omitted)
        if accepted:
            sanitized[raw_key] = safe_value
        else:
            omitted = _bounded_omitted(omitted, 1)
    return sanitized, omitted


def _sanitize_dimension_value(
    *,
    key: str,
    value: object,
    unsafe_field_policy: UnsafeFieldPolicy,
    depth: int,
) -> tuple[object, int, bool]:
    if key in _SAFE_CONTAINER_KEYS:
        if isinstance(value, Mapping):
            nested, omitted = _sanitize_mapping(
                value,
                unsafe_field_policy=unsafe_field_policy,
                depth=depth + 1,
            )
            return _freeze_mapping(nested), omitted, True
        if isinstance(value, Sequence) and not isinstance(
            value, (str, bytes, bytearray)
        ):
            return _sanitize_sequence(
                value,
                unsafe_field_policy=unsafe_field_policy,
                depth=depth + 1,
            )
        _reject_or_continue(unsafe_field_policy)
        return (), 0, False
    if key in _SAFE_ENUM_KEYS:
        if isinstance(value, str) and value in _SAFE_ENUM_VALUES:
            return value, 0, True
        _reject_or_continue(unsafe_field_policy)
        return "", 0, False
    if key in _SAFE_COUNT_KEYS:
        if _is_safe_count(value):
            return value, 0, True
        _reject_or_continue(unsafe_field_policy)
        return 0, 0, False
    if key in _SAFE_TIMESTAMP_KEYS:
        if isinstance(value, datetime) and value.tzinfo is not None:
            return _iso(value), 0, True
        _reject_or_continue(unsafe_field_policy)
        return "", 0, False
    if key in _SAFE_FINGERPRINT_KEYS:
        if isinstance(value, str) and _is_correlation_fingerprint(value):
            return value, 0, True
        _reject_or_continue(unsafe_field_policy)
        return "", 0, False
    _reject_or_continue(unsafe_field_policy)
    return "", 0, False


def _sanitize_sequence(
    value: Sequence[object],
    *,
    unsafe_field_policy: UnsafeFieldPolicy,
    depth: int,
) -> tuple[object, int, bool]:
    if depth > MAX_DIMENSION_DEPTH:
        _reject_or_continue(unsafe_field_policy)
        return (), 1, True
    sanitized: list[object] = []
    omitted = 0
    for index, item in enumerate(value):
        if index >= MAX_DIMENSION_SEQUENCE_ITEMS:
            _reject_or_continue(unsafe_field_policy)
            omitted = _bounded_omitted(omitted, 1)
            continue
        if isinstance(item, str) and item in _SAFE_ENUM_VALUES:
            sanitized.append(item)
            continue
        if _is_safe_count(item):
            sanitized.append(item)
            continue
        if isinstance(item, datetime) and item.tzinfo is not None:
            sanitized.append(_iso(item))
            continue
        if isinstance(item, Mapping):
            nested, nested_omitted = _sanitize_mapping(
                item,
                unsafe_field_policy=unsafe_field_policy,
                depth=depth + 1,
            )
            sanitized.append(_freeze_mapping(nested))
            omitted = _bounded_omitted(omitted, nested_omitted)
            continue
        _reject_or_continue(unsafe_field_policy)
        omitted = _bounded_omitted(omitted, 1)
    return tuple(sanitized), omitted, True


def _validate_optional(
    value: str | None,
    permitted: frozenset[str],
    field_name: str,
) -> None:
    if value is not None and value not in permitted:
        raise RecordingMediaObservabilityError(
            f"recording_media_observability_{field_name}_invalid"
        )


def _reject_or_continue(policy: UnsafeFieldPolicy) -> None:
    if policy == "reject":
        raise RecordingMediaObservabilityError(
            "recording_media_observability_unsafe_dimension_rejected"
        )


def _is_safe_count(value: object) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= MAX_SAFE_COUNT
    )


def _bounded_omitted(current: int, additional: int) -> int:
    return min(MAX_SAFE_COUNT, current + additional)


def _is_correlation_fingerprint(value: str) -> bool:
    if not value.startswith(CORRELATION_FINGERPRINT_PREFIX):
        return False
    digest = value.removeprefix(CORRELATION_FINGERPRINT_PREFIX)
    return len(digest) == 64 and all(
        character in "0123456789abcdef" for character in digest
    )


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _increment(counter: Counter[str], key: str) -> None:
    counter[key] = min(MAX_METRIC_COUNT, counter[key] + 1)


def _freeze_mapping(value: Mapping[str, object]) -> Mapping[str, object]:
    frozen: dict[str, object] = {}
    for key, item in value.items():
        if isinstance(item, Mapping):
            frozen[key] = _freeze_mapping(item)
        elif isinstance(item, list):
            frozen[key] = tuple(item)
        elif isinstance(item, tuple):
            frozen[key] = tuple(
                _freeze_mapping(nested) if isinstance(nested, Mapping) else nested
                for nested in item
            )
        else:
            frozen[key] = item
    return MappingProxyType(frozen)


def _mutable_copy(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _mutable_copy(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_mutable_copy(item) for item in value]
    return value


def _frozen_sorted_mapping(value: Mapping[str, int]) -> Mapping[str, int]:
    return MappingProxyType(dict(sorted(value.items())))


__all__ = [
    "CORRELATION_FINGERPRINT_PREFIX",
    "MAX_SAFE_COUNT",
    "MEDIA_PLAYBACK_PROFILE",
    "MEDIA_POLICY_VERSION",
    "RecordingMediaMetricsSnapshot",
    "RecordingMediaObservation",
    "RecordingMediaObservabilityEmitter",
    "RecordingMediaObservabilityError",
    "RecordingMediaObservabilityMetrics",
    "RecordingMediaOutputCounts",
    "SafeRecordingMediaEvent",
]
