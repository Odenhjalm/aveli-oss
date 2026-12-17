from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

CANONICAL_LONG_SESSION_CLASSES = frozenset(
    {
        "short_session",
        "30_minutes",
        "60_minutes",
        "90_minutes",
        "120_minutes",
        "extended_session",
        "future_endurance",
    }
)

CANONICAL_LONG_SESSION_CLASS_ADMISSION_STATUSES = frozenset(
    {
        "admitted",
        "future",
        "blocked",
    }
)

CANONICAL_LONG_SESSION_VALIDATION_POLICIES = frozenset(
    {
        "optional_validation",
        "required_validation",
        "future_validation",
    }
)

CANONICAL_LONG_SESSION_SCENARIO_GROUPS = frozenset(
    {
        "recovery",
        "media",
        "browser_lifecycle",
        "interaction",
        "session_idle",
        "future_scale",
        "future_mobile",
    }
)

CANONICAL_LONG_SESSION_SCENARIO_ADMISSION_STATUSES = frozenset(
    {
        "required",
        "optional",
        "future",
    }
)

FORBIDDEN_LONG_SESSION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "credential",
        "credentials",
        "evidence",
        "evidence_payload",
        "observation_payload",
        "operational_confidence",
        "password",
        "performance_measurement",
        "product_truth",
        "raw_secret",
        "release_readiness",
        "resource_observation",
        "runtime_execution",
        "secret",
        "token",
        "validation_execution",
    }
)

FORBIDDEN_LONG_SESSION_METADATA_MARKERS = (
    "backend/.env",
    "service_role",
    "supabase.co",
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_nonblank(value: str, *, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    return normalized


def _normalize_token(value: str, *, field_name: str) -> str:
    return _normalize_nonblank(value, field_name=field_name).lower()


def normalize_long_session_metadata(metadata: Mapping[str, Any]) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("long session metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_LONG_SESSION_METADATA_KEYS:
            raise ValueError(f"long session metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(marker in lowered for marker in FORBIDDEN_LONG_SESSION_METADATA_MARKERS):
            raise ValueError(
                f"long session metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_LONG_SESSION_METADATA_MARKERS
        ):
            raise ValueError(
                f"long session metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(f"long session metadata references production: {key}")
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_long_session_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_scenario_ids(scenario_ids: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    normalized = tuple(
        _normalize_token(scenario_id, field_name="scenario_id")
        for scenario_id in scenario_ids
    )
    if not normalized:
        raise ValueError("long session matrix entry requires scenarios")
    if len(set(normalized)) != len(normalized):
        raise ValueError("long session scenario ids must be unique")
    unknown = set(normalized) - CANONICAL_LONG_SESSION_SCENARIO_IDS
    if unknown:
        raise ValueError("long session scenario id is not canonical")
    return normalized


@dataclass(frozen=True, slots=True)
class LongSessionMatrixOwners:
    matrix_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    metadata_owner: str
    scenario_registry_owner: str
    validation_registry_owner: str
    acceptance_platform_owner_ref: str
    cross_browser_owner_ref: str
    operational_confidence_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "matrix_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "metadata_owner",
            "scenario_registry_owner",
            "validation_registry_owner",
            "acceptance_platform_owner_ref",
            "cross_browser_owner_ref",
            "operational_confidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_long_session_scenario_definition(
    scenario: "LongSessionScenarioDefinition",
) -> None:
    if scenario.scenario_group not in CANONICAL_LONG_SESSION_SCENARIO_GROUPS:
        raise ValueError("long session scenario group is not canonical")
    if scenario.admission_status not in CANONICAL_LONG_SESSION_SCENARIO_ADMISSION_STATUSES:
        raise ValueError("long session scenario admission status is not canonical")
    if scenario.validation_policy not in CANONICAL_LONG_SESSION_VALIDATION_POLICIES:
        raise ValueError("long session scenario validation policy is not canonical")


@dataclass(frozen=True, slots=True)
class LongSessionScenarioDefinition:
    scenario_id: str
    scenario_group: str
    admission_status: str
    validation_policy: str
    description: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "scenario_id",
            _normalize_token(self.scenario_id, field_name="scenario_id"),
        )
        object.__setattr__(
            self,
            "scenario_group",
            _normalize_token(self.scenario_group, field_name="scenario_group"),
        )
        object.__setattr__(
            self,
            "admission_status",
            _normalize_token(self.admission_status, field_name="admission_status"),
        )
        object.__setattr__(
            self,
            "validation_policy",
            _normalize_token(self.validation_policy, field_name="validation_policy"),
        )
        object.__setattr__(
            self,
            "description",
            _normalize_nonblank(self.description, field_name="description"),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_long_session_metadata(self.metadata),
        )
        validate_long_session_scenario_definition(self)


CANONICAL_LONG_SESSION_SCENARIOS: tuple[LongSessionScenarioDefinition, ...] = (
    LongSessionScenarioDefinition(
        scenario_id="teacher_reconnect",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        description="Teacher reconnect validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="learner_reconnect",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        description="Learner reconnect validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="temporary_network_interruption",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        description="Temporary network interruption validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="media_interruption",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        description="Media interruption validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="camera_switching",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        description="Camera switching validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="microphone_switching",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        description="Microphone switching validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="browser_background",
        scenario_group="browser_lifecycle",
        admission_status="optional",
        validation_policy="optional_validation",
        description="Browser backgrounding validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="browser_foreground",
        scenario_group="browser_lifecycle",
        admission_status="optional",
        validation_policy="optional_validation",
        description="Browser foregrounding validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="idle_period",
        scenario_group="session_idle",
        admission_status="required",
        validation_policy="required_validation",
        description="Idle period validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="repeated_interaction",
        scenario_group="interaction",
        admission_status="required",
        validation_policy="required_validation",
        description="Repeated interaction validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="repeated_media_publication",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        description="Repeated media publication validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="repeated_media_subscription",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        description="Repeated media subscription validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="future_large_class_scenario",
        scenario_group="future_scale",
        admission_status="future",
        validation_policy="future_validation",
        description="Future large-class validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="future_multi_teacher_scenario",
        scenario_group="future_scale",
        admission_status="future",
        validation_policy="future_validation",
        description="Future multi-teacher validation scenario.",
    ),
    LongSessionScenarioDefinition(
        scenario_id="future_mobile_endurance",
        scenario_group="future_mobile",
        admission_status="future",
        validation_policy="future_validation",
        description="Future mobile endurance validation scenario.",
    ),
)

CANONICAL_LONG_SESSION_SCENARIO_IDS = frozenset(
    scenario.scenario_id for scenario in CANONICAL_LONG_SESSION_SCENARIOS
)

REQUIRED_LONG_SESSION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_LONG_SESSION_SCENARIOS
    if scenario.admission_status == "required"
)

OPTIONAL_LONG_SESSION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_LONG_SESSION_SCENARIOS
    if scenario.admission_status == "optional"
)

FUTURE_LONG_SESSION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_LONG_SESSION_SCENARIOS
    if scenario.admission_status == "future"
)


@dataclass(frozen=True, slots=True)
class LongSessionMatrixRequest:
    session_class_id: str
    duration_minutes: int | None
    validation_policy: str
    scenario_ids: tuple[str, ...]
    scheduling_metadata: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "session_class_id",
            _normalize_token(self.session_class_id, field_name="session_class_id"),
        )
        if self.duration_minutes is not None and self.duration_minutes < 0:
            raise ValueError("duration_minutes must not be negative")
        object.__setattr__(
            self,
            "validation_policy",
            _normalize_token(self.validation_policy, field_name="validation_policy"),
        )
        object.__setattr__(self, "scenario_ids", normalize_scenario_ids(self.scenario_ids))
        object.__setattr__(
            self,
            "scheduling_metadata",
            normalize_long_session_metadata(self.scheduling_metadata),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_long_session_metadata(self.metadata),
        )
        validate_long_session_matrix_request(self)


@dataclass(frozen=True, slots=True)
class LongSessionMatrixEntry:
    session_class_id: str
    duration_minutes: int | None
    admission_status: str
    validation_policy: str
    lifecycle_state: str
    scenario_ids: tuple[str, ...]
    owners: LongSessionMatrixOwners
    created_at: datetime
    updated_at: datetime
    scheduling_metadata: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "session_class_id",
            _normalize_token(self.session_class_id, field_name="session_class_id"),
        )
        if self.duration_minutes is not None and self.duration_minutes < 0:
            raise ValueError("duration_minutes must not be negative")
        object.__setattr__(
            self,
            "admission_status",
            _normalize_token(self.admission_status, field_name="admission_status"),
        )
        object.__setattr__(
            self,
            "validation_policy",
            _normalize_token(self.validation_policy, field_name="validation_policy"),
        )
        object.__setattr__(
            self,
            "lifecycle_state",
            _normalize_token(self.lifecycle_state, field_name="lifecycle_state"),
        )
        object.__setattr__(self, "scenario_ids", normalize_scenario_ids(self.scenario_ids))
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(
            self,
            "scheduling_metadata",
            normalize_long_session_metadata(self.scheduling_metadata),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_long_session_metadata(self.metadata),
        )
        validate_long_session_matrix_entry(self)


def validate_long_session_matrix_request(
    request: LongSessionMatrixRequest,
) -> None:
    if request.session_class_id not in CANONICAL_LONG_SESSION_CLASSES:
        raise ValueError("long session class is not canonical")
    if request.validation_policy not in CANONICAL_LONG_SESSION_VALIDATION_POLICIES:
        raise ValueError("long session validation policy is not canonical")


def validate_long_session_matrix_entry(entry: LongSessionMatrixEntry) -> None:
    if entry.session_class_id not in CANONICAL_LONG_SESSION_CLASSES:
        raise ValueError("long session matrix entry has non-canonical class")
    if entry.admission_status not in CANONICAL_LONG_SESSION_CLASS_ADMISSION_STATUSES:
        raise ValueError("long session matrix entry has non-canonical admission")
    if entry.validation_policy not in CANONICAL_LONG_SESSION_VALIDATION_POLICIES:
        raise ValueError("long session matrix entry has non-canonical policy")
    if entry.updated_at < entry.created_at:
        raise ValueError("long session matrix update time cannot precede creation time")
    if entry.admission_status == "admitted" and entry.validation_policy == "future_validation":
        raise ValueError("future validation cannot be admitted")
