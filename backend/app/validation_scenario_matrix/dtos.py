from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..long_session_matrix.dtos import CANONICAL_LONG_SESSION_CLASSES

CANONICAL_VALIDATION_SCENARIO_GROUPS = frozenset(
    {
        "baseline",
        "continuity",
        "synchronization",
        "media",
        "controls",
        "recovery",
        "network",
        "browser_lifecycle",
        "idle",
        "interaction",
        "future_scale",
        "future_mobile",
        "out_of_scope_runtime",
    }
)

CANONICAL_VALIDATION_SCENARIO_ADMISSION_STATUSES = frozenset(
    {
        "required",
        "optional",
        "future",
        "out_of_scope",
    }
)

CANONICAL_VALIDATION_SCENARIO_POLICIES = frozenset(
    {
        "required_validation",
        "optional_validation",
        "future_validation",
        "out_of_scope",
    }
)

CANONICAL_VALIDATION_SCENARIO_SUPPORT_REQUIREMENTS = frozenset(
    {
        "always",
        "requires_device_support",
        "requires_pr8_support_posture",
        "future_authority_required",
        "out_of_scope",
    }
)

FORBIDDEN_VALIDATION_SCENARIO_METADATA_KEYS = frozenset(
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
        "scenario_execution",
        "secret",
        "token",
        "validation_execution",
    }
)

FORBIDDEN_VALIDATION_SCENARIO_METADATA_MARKERS = (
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


def normalize_validation_scenario_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("validation scenario metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_VALIDATION_SCENARIO_METADATA_KEYS:
            raise ValueError(f"validation scenario metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_VALIDATION_SCENARIO_METADATA_MARKERS
        ):
            raise ValueError(
                f"validation scenario metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_VALIDATION_SCENARIO_METADATA_MARKERS
        ):
            raise ValueError(
                f"validation scenario metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(f"validation scenario metadata references production: {key}")
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_validation_scenario_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_duration_class_ids(
    duration_class_ids: tuple[str, ...] | list[str],
) -> tuple[str, ...]:
    normalized = tuple(
        _normalize_token(duration_class_id, field_name="duration_class_id")
        for duration_class_id in duration_class_ids
    )
    if not normalized:
        raise ValueError("validation scenario requires duration class ids")
    if len(set(normalized)) != len(normalized):
        raise ValueError("validation scenario duration class ids must be unique")
    unknown = set(normalized) - CANONICAL_LONG_SESSION_CLASSES
    if unknown:
        raise ValueError("validation scenario duration class id is not canonical")
    return normalized


def normalize_validation_scenario_ids(
    scenario_ids: tuple[str, ...] | list[str],
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    normalized = tuple(
        _normalize_token(scenario_id, field_name="scenario_id")
        for scenario_id in scenario_ids
    )
    if not allow_empty and not normalized:
        raise ValueError("validation scenario id list must not be empty")
    if len(set(normalized)) != len(normalized):
        raise ValueError("validation scenario ids must be unique")
    return normalized


def normalize_authority_refs(authority_refs: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    normalized = tuple(
        _normalize_nonblank(authority_ref, field_name="authority_ref")
        for authority_ref in authority_refs
    )
    if not normalized:
        raise ValueError("validation scenario requires source authority refs")
    if len(set(normalized)) != len(normalized):
        raise ValueError("validation scenario source authority refs must be unique")
    return normalized


@dataclass(frozen=True, slots=True)
class ValidationScenarioOwners:
    matrix_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    grouping_owner: str
    relationship_owner: str
    metadata_owner: str
    long_session_matrix_owner_ref: str
    acceptance_platform_owner_ref: str
    cross_browser_owner_ref: str
    live_classroom_owner_ref: str
    operational_confidence_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "matrix_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "grouping_owner",
            "relationship_owner",
            "metadata_owner",
            "long_session_matrix_owner_ref",
            "acceptance_platform_owner_ref",
            "cross_browser_owner_ref",
            "live_classroom_owner_ref",
            "operational_confidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_validation_scenario_definition(
    scenario: "ValidationScenarioDefinition",
) -> None:
    if scenario.scenario_group not in CANONICAL_VALIDATION_SCENARIO_GROUPS:
        raise ValueError("validation scenario group is not canonical")
    if scenario.admission_status not in CANONICAL_VALIDATION_SCENARIO_ADMISSION_STATUSES:
        raise ValueError("validation scenario admission status is not canonical")
    if scenario.validation_policy not in CANONICAL_VALIDATION_SCENARIO_POLICIES:
        raise ValueError("validation scenario policy is not canonical")
    if (
        scenario.support_requirement
        not in CANONICAL_VALIDATION_SCENARIO_SUPPORT_REQUIREMENTS
    ):
        raise ValueError("validation scenario support requirement is not canonical")
    if scenario.admission_status == "required" and (
        scenario.validation_policy != "required_validation"
    ):
        raise ValueError("required scenario must use required validation")
    if scenario.admission_status == "optional" and (
        scenario.validation_policy != "optional_validation"
    ):
        raise ValueError("optional scenario must use optional validation")
    if scenario.admission_status == "future" and (
        scenario.validation_policy != "future_validation"
    ):
        raise ValueError("future scenario must use future validation")
    if scenario.admission_status == "out_of_scope" and (
        scenario.validation_policy != "out_of_scope"
    ):
        raise ValueError("out-of-scope scenario must use out-of-scope policy")


@dataclass(frozen=True, slots=True)
class ValidationScenarioDefinition:
    scenario_id: str
    scenario_name: str
    scenario_group: str
    admission_status: str
    validation_policy: str
    support_requirement: str
    duration_class_ids: tuple[str, ...]
    relationship_ids: tuple[str, ...]
    source_authority_refs: tuple[str, ...]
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
            "scenario_name",
            _normalize_nonblank(self.scenario_name, field_name="scenario_name"),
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
            "support_requirement",
            _normalize_token(self.support_requirement, field_name="support_requirement"),
        )
        object.__setattr__(
            self,
            "duration_class_ids",
            normalize_duration_class_ids(self.duration_class_ids),
        )
        object.__setattr__(
            self,
            "relationship_ids",
            normalize_validation_scenario_ids(
                self.relationship_ids,
                allow_empty=True,
            ),
        )
        object.__setattr__(
            self,
            "source_authority_refs",
            normalize_authority_refs(self.source_authority_refs),
        )
        object.__setattr__(
            self,
            "description",
            _normalize_nonblank(self.description, field_name="description"),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_validation_scenario_metadata(self.metadata),
        )
        validate_validation_scenario_definition(self)


ACCEPTANCE_PLATFORM_REF = "PR.7 Two-Party Acceptance Platform"
CROSS_BROWSER_REF = "PR.8 Cross-Browser Acceptance Validation"
LIVE_CLASSROOM_REF = "Live Classroom Authority"
PR9_AUTHORITY_REF = "PR.9 Performance & Long Session Validation Authority"

REQUIRED_DURATION_CLASSES = ("30_minutes", "60_minutes")
OPTIONAL_DURATION_CLASSES = ("90_minutes",)
FUTURE_DURATION_CLASSES = (
    "120_minutes",
    "extended_session",
    "future_endurance",
)
SHORT_AND_REQUIRED_DURATION_CLASSES = (
    "short_session",
    "30_minutes",
    "60_minutes",
)

CANONICAL_VALIDATION_SCENARIOS: tuple[ValidationScenarioDefinition, ...] = (
    ValidationScenarioDefinition(
        scenario_id="normal_lesson",
        scenario_name="Normal lesson",
        scenario_group="baseline",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=SHORT_AND_REQUIRED_DURATION_CLASSES,
        relationship_ids=(),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Accepted teacher and learner remain in an ordinary lesson.",
    ),
    ValidationScenarioDefinition(
        scenario_id="teacher_duration_continuity",
        scenario_name="Teacher remains connected for required duration",
        scenario_group="continuity",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Teacher session authority and classroom state remain stable.",
    ),
    ValidationScenarioDefinition(
        scenario_id="learner_duration_continuity",
        scenario_name="Learner remains connected for required duration",
        scenario_group="continuity",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Learner subscription, rendering, audio, and video remain stable.",
    ),
    ValidationScenarioDefinition(
        scenario_id="teacher_learner_synchronization",
        scenario_name="Teacher and learner remain synchronized",
        scenario_group="synchronization",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=(
            "teacher_duration_continuity",
            "learner_duration_continuity",
        ),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Live state, media state, and visible product state remain coherent.",
    ),
    ValidationScenarioDefinition(
        scenario_id="media_continuity",
        scenario_name="Media continuity",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("teacher_learner_synchronization",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Audio and video continue or fail closed with recovery evidence.",
    ),
    ValidationScenarioDefinition(
        scenario_id="repeated_teacher_controls",
        scenario_name="Repeated mute/unmute and camera on/off",
        scenario_group="controls",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("normal_lesson", "media_continuity"),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Teacher controls remain responsive during sustained session use.",
    ),
    ValidationScenarioDefinition(
        scenario_id="camera_switch",
        scenario_name="Camera switch",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="requires_device_support",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("media_continuity",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Camera switching remains stable when device support exists.",
    ),
    ValidationScenarioDefinition(
        scenario_id="microphone_switch",
        scenario_name="Microphone switch",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="requires_device_support",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("media_continuity",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Microphone switching remains stable when device support exists.",
    ),
    ValidationScenarioDefinition(
        scenario_id="repeated_camera_switch",
        scenario_name="Repeated camera switch",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="requires_device_support",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("camera_switch",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Repeated camera switching remains stable when supported.",
    ),
    ValidationScenarioDefinition(
        scenario_id="repeated_effect_toggles",
        scenario_name="Repeated background blur and image toggles",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="requires_pr8_support_posture",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("media_continuity",),
        source_authority_refs=(
            ACCEPTANCE_PLATFORM_REF,
            CROSS_BROWSER_REF,
            LIVE_CLASSROOM_REF,
        ),
        description="Video effects remain stable or fail closed under PR.8 posture.",
    ),
    ValidationScenarioDefinition(
        scenario_id="idle_period",
        scenario_name="Idle period during live session",
        scenario_group="idle",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Session remains healthy during a brief non-interactive period.",
    ),
    ValidationScenarioDefinition(
        scenario_id="high_interaction_period",
        scenario_name="High interaction period",
        scenario_group="interaction",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("repeated_teacher_controls",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Session remains healthy under ordinary repeated interaction.",
    ),
    ValidationScenarioDefinition(
        scenario_id="teacher_reconnect",
        scenario_name="Teacher reconnect",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Teacher recovers from accepted reconnect scenario.",
    ),
    ValidationScenarioDefinition(
        scenario_id="learner_reconnect",
        scenario_name="Learner reconnect",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Learner recovers from accepted reconnect scenario.",
    ),
    ValidationScenarioDefinition(
        scenario_id="teacher_reconnect_during_media",
        scenario_name="Teacher reconnect during media",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("teacher_reconnect", "media_continuity"),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Teacher reconnect is validated while media continuity is active.",
    ),
    ValidationScenarioDefinition(
        scenario_id="learner_reconnect_during_media",
        scenario_name="Learner reconnect during media",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("learner_reconnect", "media_continuity"),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Learner reconnect is validated while media continuity is active.",
    ),
    ValidationScenarioDefinition(
        scenario_id="temporary_network_interruption",
        scenario_name="Temporary network interruption",
        scenario_group="network",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("teacher_learner_synchronization",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Session resilience is classified deterministically.",
    ),
    ValidationScenarioDefinition(
        scenario_id="extended_network_interruption",
        scenario_name="Extended network interruption",
        scenario_group="network",
        admission_status="optional",
        validation_policy="optional_validation",
        support_requirement="always",
        duration_class_ids=OPTIONAL_DURATION_CLASSES,
        relationship_ids=("temporary_network_interruption",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Extended interruption validates additional confidence only.",
    ),
    ValidationScenarioDefinition(
        scenario_id="media_interruption",
        scenario_name="Media interruption",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("media_continuity",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Capture or track interruption recovers or fails closed.",
    ),
    ValidationScenarioDefinition(
        scenario_id="media_publication_restart",
        scenario_name="Media publication restart",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("media_interruption",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Media publication restart is modeled as a validation scenario.",
    ),
    ValidationScenarioDefinition(
        scenario_id="media_subscription_restart",
        scenario_name="Media subscription restart",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=("media_interruption",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Media subscription restart is modeled as a validation scenario.",
    ),
    ValidationScenarioDefinition(
        scenario_id="multiple_media_restarts",
        scenario_name="Multiple media restarts",
        scenario_group="media",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=(
            "media_publication_restart",
            "media_subscription_restart",
        ),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Repeated media restart situations are modeled without execution.",
    ),
    ValidationScenarioDefinition(
        scenario_id="recovery_after_interruption",
        scenario_name="Recovery after interruption",
        scenario_group="recovery",
        admission_status="required",
        validation_policy="required_validation",
        support_requirement="always",
        duration_class_ids=REQUIRED_DURATION_CLASSES,
        relationship_ids=(
            "teacher_reconnect",
            "learner_reconnect",
            "temporary_network_interruption",
            "media_interruption",
        ),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Accepted interruption recovery is modeled for later validation.",
    ),
    ValidationScenarioDefinition(
        scenario_id="browser_background",
        scenario_name="Browser background",
        scenario_group="browser_lifecycle",
        admission_status="optional",
        validation_policy="optional_validation",
        support_requirement="requires_pr8_support_posture",
        duration_class_ids=OPTIONAL_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(
            ACCEPTANCE_PLATFORM_REF,
            CROSS_BROWSER_REF,
            LIVE_CLASSROOM_REF,
        ),
        description="Browser backgrounding may extend release confidence.",
    ),
    ValidationScenarioDefinition(
        scenario_id="browser_foreground",
        scenario_name="Browser foreground",
        scenario_group="browser_lifecycle",
        admission_status="optional",
        validation_policy="optional_validation",
        support_requirement="requires_pr8_support_posture",
        duration_class_ids=OPTIONAL_DURATION_CLASSES,
        relationship_ids=("browser_background",),
        source_authority_refs=(
            ACCEPTANCE_PLATFORM_REF,
            CROSS_BROWSER_REF,
            LIVE_CLASSROOM_REF,
        ),
        description="Browser foregrounding is modeled as continuation of backgrounding.",
    ),
    ValidationScenarioDefinition(
        scenario_id="long_idle_period",
        scenario_name="Long idle period",
        scenario_group="idle",
        admission_status="optional",
        validation_policy="optional_validation",
        support_requirement="always",
        duration_class_ids=OPTIONAL_DURATION_CLASSES,
        relationship_ids=("idle_period",),
        source_authority_refs=(ACCEPTANCE_PLATFORM_REF, LIVE_CLASSROOM_REF),
        description="Long idle timeout proof may extend release-owner confidence.",
    ),
    ValidationScenarioDefinition(
        scenario_id="future_large_classroom",
        scenario_name="Future large classroom",
        scenario_group="future_scale",
        admission_status="future",
        validation_policy="future_validation",
        support_requirement="future_authority_required",
        duration_class_ids=FUTURE_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(PR9_AUTHORITY_REF, LIVE_CLASSROOM_REF),
        description="Large classroom validation is reserved for future scale authority.",
    ),
    ValidationScenarioDefinition(
        scenario_id="future_multi_teacher",
        scenario_name="Future multi-teacher",
        scenario_group="future_scale",
        admission_status="future",
        validation_policy="future_validation",
        support_requirement="future_authority_required",
        duration_class_ids=FUTURE_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(PR9_AUTHORITY_REF, LIVE_CLASSROOM_REF),
        description="Multi-teacher validation is reserved for future authority.",
    ),
    ValidationScenarioDefinition(
        scenario_id="future_mobile_endurance",
        scenario_name="Future mobile endurance",
        scenario_group="future_mobile",
        admission_status="future",
        validation_policy="future_validation",
        support_requirement="future_authority_required",
        duration_class_ids=FUTURE_DURATION_CLASSES,
        relationship_ids=("normal_lesson",),
        source_authority_refs=(PR9_AUTHORITY_REF, CROSS_BROWSER_REF),
        description="Mobile endurance must consume future PR.8 mobile posture first.",
    ),
    ValidationScenarioDefinition(
        scenario_id="overnight_idle_soak",
        scenario_name="Overnight idle soak",
        scenario_group="out_of_scope_runtime",
        admission_status="out_of_scope",
        validation_policy="out_of_scope",
        support_requirement="out_of_scope",
        duration_class_ids=("future_endurance",),
        relationship_ids=(),
        source_authority_refs=(PR9_AUTHORITY_REF,),
        description="Infrastructure soak testing is outside PR.9 product validation.",
    ),
    ValidationScenarioDefinition(
        scenario_id="native_app_endurance",
        scenario_name="Native app endurance",
        scenario_group="out_of_scope_runtime",
        admission_status="out_of_scope",
        validation_policy="out_of_scope",
        support_requirement="out_of_scope",
        duration_class_ids=("future_endurance",),
        relationship_ids=(),
        source_authority_refs=(PR9_AUTHORITY_REF,),
        description="Native runtimes are outside PR.9 browser-session validation.",
    ),
)

CANONICAL_VALIDATION_SCENARIO_IDS = frozenset(
    scenario.scenario_id for scenario in CANONICAL_VALIDATION_SCENARIOS
)

REQUIRED_VALIDATION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_VALIDATION_SCENARIOS
    if scenario.admission_status == "required"
)

OPTIONAL_VALIDATION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_VALIDATION_SCENARIOS
    if scenario.admission_status == "optional"
)

FUTURE_VALIDATION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_VALIDATION_SCENARIOS
    if scenario.admission_status == "future"
)

OUT_OF_SCOPE_VALIDATION_SCENARIO_IDS = frozenset(
    scenario.scenario_id
    for scenario in CANONICAL_VALIDATION_SCENARIOS
    if scenario.admission_status == "out_of_scope"
)

CANONICAL_VALIDATION_SCENARIO_REGISTRY = MappingProxyType(
    {
        scenario.scenario_id: scenario
        for scenario in CANONICAL_VALIDATION_SCENARIOS
    }
)


@dataclass(frozen=True, slots=True)
class ValidationScenarioRequest:
    scenario_id: str
    scenario_name: str
    scenario_group: str
    admission_status: str
    validation_policy: str
    support_requirement: str
    duration_class_ids: tuple[str, ...]
    relationship_ids: tuple[str, ...]
    source_authority_refs: tuple[str, ...]
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_definition(
        cls,
        definition: ValidationScenarioDefinition,
    ) -> "ValidationScenarioRequest":
        return cls(
            scenario_id=definition.scenario_id,
            scenario_name=definition.scenario_name,
            scenario_group=definition.scenario_group,
            admission_status=definition.admission_status,
            validation_policy=definition.validation_policy,
            support_requirement=definition.support_requirement,
            duration_class_ids=definition.duration_class_ids,
            relationship_ids=definition.relationship_ids,
            source_authority_refs=definition.source_authority_refs,
            metadata=definition.metadata,
        )

    def __post_init__(self) -> None:
        definition = ValidationScenarioDefinition(
            scenario_id=self.scenario_id,
            scenario_name=self.scenario_name,
            scenario_group=self.scenario_group,
            admission_status=self.admission_status,
            validation_policy=self.validation_policy,
            support_requirement=self.support_requirement,
            duration_class_ids=self.duration_class_ids,
            relationship_ids=self.relationship_ids,
            source_authority_refs=self.source_authority_refs,
            description="Validation scenario request.",
            metadata=self.metadata,
        )
        object.__setattr__(self, "scenario_id", definition.scenario_id)
        object.__setattr__(self, "scenario_name", definition.scenario_name)
        object.__setattr__(self, "scenario_group", definition.scenario_group)
        object.__setattr__(self, "admission_status", definition.admission_status)
        object.__setattr__(self, "validation_policy", definition.validation_policy)
        object.__setattr__(self, "support_requirement", definition.support_requirement)
        object.__setattr__(self, "duration_class_ids", definition.duration_class_ids)
        object.__setattr__(self, "relationship_ids", definition.relationship_ids)
        object.__setattr__(
            self,
            "source_authority_refs",
            definition.source_authority_refs,
        )
        object.__setattr__(self, "metadata", definition.metadata)
        if self.scenario_id not in CANONICAL_VALIDATION_SCENARIO_IDS:
            raise ValueError("validation scenario id is not canonical")


@dataclass(frozen=True, slots=True)
class ValidationScenarioEntry:
    scenario_id: str
    scenario_name: str
    scenario_group: str
    admission_status: str
    validation_policy: str
    support_requirement: str
    lifecycle_state: str
    duration_class_ids: tuple[str, ...]
    relationship_ids: tuple[str, ...]
    source_authority_refs: tuple[str, ...]
    owners: ValidationScenarioOwners
    created_at: datetime
    updated_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "scenario_id",
            _normalize_token(self.scenario_id, field_name="scenario_id"),
        )
        object.__setattr__(
            self,
            "scenario_name",
            _normalize_nonblank(self.scenario_name, field_name="scenario_name"),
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
            "support_requirement",
            _normalize_token(self.support_requirement, field_name="support_requirement"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(
            self,
            "duration_class_ids",
            normalize_duration_class_ids(self.duration_class_ids),
        )
        object.__setattr__(
            self,
            "relationship_ids",
            normalize_validation_scenario_ids(
                self.relationship_ids,
                allow_empty=True,
            ),
        )
        object.__setattr__(
            self,
            "source_authority_refs",
            normalize_authority_refs(self.source_authority_refs),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_validation_scenario_metadata(self.metadata),
        )
        validate_validation_scenario_entry(self)


def validate_validation_scenario_request(request: ValidationScenarioRequest) -> None:
    if request.scenario_id not in CANONICAL_VALIDATION_SCENARIO_IDS:
        raise ValueError("validation scenario request has non-canonical id")
    unknown_relationships = set(request.relationship_ids) - CANONICAL_VALIDATION_SCENARIO_IDS
    if unknown_relationships:
        raise ValueError("validation scenario relationship id is not canonical")


def validate_validation_scenario_entry(entry: ValidationScenarioEntry) -> None:
    if entry.scenario_id not in CANONICAL_VALIDATION_SCENARIO_IDS:
        raise ValueError("validation scenario entry has non-canonical id")
    definition = CANONICAL_VALIDATION_SCENARIO_REGISTRY[entry.scenario_id]
    if entry.scenario_group != definition.scenario_group:
        raise ValueError("validation scenario entry group differs from canonical")
    if entry.admission_status != definition.admission_status:
        raise ValueError("validation scenario entry admission differs from canonical")
    if entry.validation_policy != definition.validation_policy:
        raise ValueError("validation scenario entry policy differs from canonical")
    if entry.updated_at < entry.created_at:
        raise ValueError("validation scenario update time cannot precede creation")
    unknown_relationships = set(entry.relationship_ids) - CANONICAL_VALIDATION_SCENARIO_IDS
    if unknown_relationships:
        raise ValueError("validation scenario relationship id is not canonical")


def validate_canonical_validation_scenario_registry() -> None:
    if len(CANONICAL_VALIDATION_SCENARIO_IDS) != len(CANONICAL_VALIDATION_SCENARIOS):
        raise ValueError("canonical validation scenario ids must be unique")
    for scenario in CANONICAL_VALIDATION_SCENARIOS:
        unknown_relationships = (
            set(scenario.relationship_ids) - CANONICAL_VALIDATION_SCENARIO_IDS
        )
        if unknown_relationships:
            raise ValueError("canonical validation scenario relationship is unknown")
        if scenario.scenario_id in scenario.relationship_ids:
            raise ValueError("validation scenario cannot relate to itself")


validate_canonical_validation_scenario_registry()
