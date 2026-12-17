"""PR.9 Resource Observation.

This package owns passive resource observation identity, lifecycle, metadata,
registry, admission, timestamps, persistence, and audit only. It does not
control runtime, validate continuity, validate recovery, diagnose performance,
score performance, compose Operational Confidence, project release readiness,
or own Acceptance Platform truth.
"""

from .capabilities import (
    FORBIDDEN_RESOURCE_OBSERVATION_CAPABILITIES,
    OWNED_RESOURCE_OBSERVATION_CAPABILITIES,
    RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN,
    RESOURCE_OBSERVATION_CAPABILITY_OWNED,
    ResourceObservationCapabilityDecision,
    classify_resource_observation_capabilities,
    classify_resource_observation_capability,
)
from .dtos import (
    CANONICAL_RESOURCE_OBSERVATION_ADMISSION_STATUSES,
    CANONICAL_RESOURCE_OBSERVATION_DOMAINS,
    CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS,
    CANONICAL_RESOURCE_OBSERVATION_DOMAIN_GROUPS,
    CANONICAL_RESOURCE_OBSERVATION_DOMAIN_REGISTRY,
    CANONICAL_RESOURCE_OBSERVATION_POLICIES,
    ResourceObservationDomainDefinition,
    ResourceObservationEntry,
    ResourceObservationOwners,
    ResourceObservationRequest,
    normalize_operational_domain_id,
    normalize_operational_observation_id,
    normalize_resource_domain_id,
    normalize_resource_observation_id,
    normalize_resource_observation_metadata,
    validate_resource_observation_domain,
    validate_resource_observation_domain_registry,
    validate_resource_observation_entry,
)
from .lifecycle import (
    RESOURCE_OBSERVATION_LIFECYCLE_STATES,
    RESOURCE_OBSERVATION_LIFECYCLE_TRANSITIONS,
    TERMINAL_RESOURCE_OBSERVATION_LIFECYCLE_STATES,
    can_transition_resource_observation_state,
    validate_resource_observation_transition,
)

__all__ = [
    "CANONICAL_RESOURCE_OBSERVATION_ADMISSION_STATUSES",
    "CANONICAL_RESOURCE_OBSERVATION_DOMAINS",
    "CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS",
    "CANONICAL_RESOURCE_OBSERVATION_DOMAIN_GROUPS",
    "CANONICAL_RESOURCE_OBSERVATION_DOMAIN_REGISTRY",
    "CANONICAL_RESOURCE_OBSERVATION_POLICIES",
    "FORBIDDEN_RESOURCE_OBSERVATION_CAPABILITIES",
    "OWNED_RESOURCE_OBSERVATION_CAPABILITIES",
    "RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN",
    "RESOURCE_OBSERVATION_CAPABILITY_OWNED",
    "RESOURCE_OBSERVATION_LIFECYCLE_STATES",
    "RESOURCE_OBSERVATION_LIFECYCLE_TRANSITIONS",
    "ResourceObservationCapabilityDecision",
    "ResourceObservationDomainDefinition",
    "ResourceObservationEntry",
    "ResourceObservationOwners",
    "ResourceObservationRequest",
    "TERMINAL_RESOURCE_OBSERVATION_LIFECYCLE_STATES",
    "can_transition_resource_observation_state",
    "classify_resource_observation_capabilities",
    "classify_resource_observation_capability",
    "normalize_operational_domain_id",
    "normalize_operational_observation_id",
    "normalize_resource_domain_id",
    "normalize_resource_observation_id",
    "normalize_resource_observation_metadata",
    "validate_resource_observation_domain",
    "validate_resource_observation_domain_registry",
    "validate_resource_observation_entry",
    "validate_resource_observation_transition",
]
