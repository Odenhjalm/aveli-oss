"""PR.9 Operational Observation Runtime.

This package owns passive observation identity, lifecycle, metadata, registry,
admission, timestamps, persistence, and audit only. It does not control
runtime, observe resources, validate continuity, validate recovery, diagnose
performance, compose Operational Confidence, project release readiness, or own
Acceptance Platform truth.
"""

from .capabilities import (
    FORBIDDEN_OPERATIONAL_OBSERVATION_CAPABILITIES,
    OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN,
    OPERATIONAL_OBSERVATION_CAPABILITY_OWNED,
    OWNED_OPERATIONAL_OBSERVATION_CAPABILITIES,
    OperationalObservationCapabilityDecision,
    classify_operational_observation_capabilities,
    classify_operational_observation_capability,
)
from .dtos import (
    CANONICAL_OPERATIONAL_OBSERVATION_ADMISSION_STATUSES,
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS,
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS,
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_GROUPS,
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_REGISTRY,
    CANONICAL_OPERATIONAL_OBSERVATION_POLICIES,
    OperationalObservationDomainDefinition,
    OperationalObservationEntry,
    OperationalObservationOwners,
    OperationalObservationRequest,
    normalize_domain_id,
    normalize_observation_id,
    normalize_operational_observation_metadata,
    normalize_session_class_id,
    normalize_validation_scenario_id,
    validate_operational_observation_domain,
    validate_operational_observation_domain_registry,
    validate_operational_observation_entry,
)
from .lifecycle import (
    OPERATIONAL_OBSERVATION_LIFECYCLE_STATES,
    OPERATIONAL_OBSERVATION_LIFECYCLE_TRANSITIONS,
    TERMINAL_OPERATIONAL_OBSERVATION_LIFECYCLE_STATES,
    can_transition_operational_observation_state,
    validate_operational_observation_transition,
)

__all__ = [
    "CANONICAL_OPERATIONAL_OBSERVATION_ADMISSION_STATUSES",
    "CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS",
    "CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS",
    "CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_GROUPS",
    "CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_REGISTRY",
    "CANONICAL_OPERATIONAL_OBSERVATION_POLICIES",
    "FORBIDDEN_OPERATIONAL_OBSERVATION_CAPABILITIES",
    "OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN",
    "OPERATIONAL_OBSERVATION_CAPABILITY_OWNED",
    "OPERATIONAL_OBSERVATION_LIFECYCLE_STATES",
    "OPERATIONAL_OBSERVATION_LIFECYCLE_TRANSITIONS",
    "OWNED_OPERATIONAL_OBSERVATION_CAPABILITIES",
    "OperationalObservationCapabilityDecision",
    "OperationalObservationDomainDefinition",
    "OperationalObservationEntry",
    "OperationalObservationOwners",
    "OperationalObservationRequest",
    "TERMINAL_OPERATIONAL_OBSERVATION_LIFECYCLE_STATES",
    "can_transition_operational_observation_state",
    "classify_operational_observation_capabilities",
    "classify_operational_observation_capability",
    "normalize_domain_id",
    "normalize_observation_id",
    "normalize_operational_observation_metadata",
    "normalize_session_class_id",
    "normalize_validation_scenario_id",
    "validate_operational_observation_domain",
    "validate_operational_observation_domain_registry",
    "validate_operational_observation_entry",
    "validate_operational_observation_transition",
]
