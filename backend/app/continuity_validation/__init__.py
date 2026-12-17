"""PR.9 Continuity Validation.

This package owns continuity validation identity, lifecycle, metadata, registry,
admission, timestamps, persistence, and audit only. It validates sustained
operational continuity without diagnosing runtime, mutating runtime, validating
recovery, composing Operational Confidence, projecting release readiness, or
owning Acceptance Platform truth.
"""

from .capabilities import (
    CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN,
    CONTINUITY_VALIDATION_CAPABILITY_OWNED,
    FORBIDDEN_CONTINUITY_VALIDATION_CAPABILITIES,
    OWNED_CONTINUITY_VALIDATION_CAPABILITIES,
    ContinuityValidationCapabilityDecision,
    classify_continuity_validation_capabilities,
    classify_continuity_validation_capability,
)
from .dtos import (
    CANONICAL_CONTINUITY_VALIDATION_ADMISSION_STATUSES,
    CANONICAL_CONTINUITY_VALIDATION_DOMAINS,
    CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS,
    CANONICAL_CONTINUITY_VALIDATION_DOMAIN_GROUPS,
    CANONICAL_CONTINUITY_VALIDATION_DOMAIN_REGISTRY,
    CANONICAL_CONTINUITY_VALIDATION_POLICIES,
    CANONICAL_CONTINUITY_VALIDATION_STATUSES,
    ContinuityValidationDomainDefinition,
    ContinuityValidationEntry,
    ContinuityValidationOwners,
    ContinuityValidationRequest,
    normalize_continuity_domain_id,
    normalize_continuity_status,
    normalize_continuity_validation_id,
    normalize_continuity_validation_metadata,
    normalize_operational_domain_id,
    normalize_operational_observation_id,
    normalize_resource_domain_id,
    normalize_resource_observation_id,
    validate_continuity_validation_domain,
    validate_continuity_validation_domain_registry,
    validate_continuity_validation_entry,
)
from .lifecycle import (
    CONTINUITY_VALIDATION_LIFECYCLE_STATES,
    CONTINUITY_VALIDATION_LIFECYCLE_TRANSITIONS,
    TERMINAL_CONTINUITY_VALIDATION_LIFECYCLE_STATES,
    can_transition_continuity_validation_state,
    validate_continuity_validation_transition,
)

__all__ = [
    "CANONICAL_CONTINUITY_VALIDATION_ADMISSION_STATUSES",
    "CANONICAL_CONTINUITY_VALIDATION_DOMAINS",
    "CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS",
    "CANONICAL_CONTINUITY_VALIDATION_DOMAIN_GROUPS",
    "CANONICAL_CONTINUITY_VALIDATION_DOMAIN_REGISTRY",
    "CANONICAL_CONTINUITY_VALIDATION_POLICIES",
    "CANONICAL_CONTINUITY_VALIDATION_STATUSES",
    "CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN",
    "CONTINUITY_VALIDATION_CAPABILITY_OWNED",
    "CONTINUITY_VALIDATION_LIFECYCLE_STATES",
    "CONTINUITY_VALIDATION_LIFECYCLE_TRANSITIONS",
    "ContinuityValidationCapabilityDecision",
    "ContinuityValidationDomainDefinition",
    "ContinuityValidationEntry",
    "ContinuityValidationOwners",
    "ContinuityValidationRequest",
    "FORBIDDEN_CONTINUITY_VALIDATION_CAPABILITIES",
    "OWNED_CONTINUITY_VALIDATION_CAPABILITIES",
    "TERMINAL_CONTINUITY_VALIDATION_LIFECYCLE_STATES",
    "can_transition_continuity_validation_state",
    "classify_continuity_validation_capabilities",
    "classify_continuity_validation_capability",
    "normalize_continuity_domain_id",
    "normalize_continuity_status",
    "normalize_continuity_validation_id",
    "normalize_continuity_validation_metadata",
    "normalize_operational_domain_id",
    "normalize_operational_observation_id",
    "normalize_resource_domain_id",
    "normalize_resource_observation_id",
    "validate_continuity_validation_domain",
    "validate_continuity_validation_domain_registry",
    "validate_continuity_validation_entry",
    "validate_continuity_validation_transition",
]
