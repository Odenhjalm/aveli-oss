"""PR.9 Validation Scenario Foundation.

This package owns validation scenario identity, lifecycle, metadata, grouping,
registry, admission, composition, relationships, and duration binding only. It
does not execute scenarios, observe runtime, measure performance, compose
Operational Confidence, project release readiness, or own Acceptance Platform
truth.
"""

from .capabilities import (
    FORBIDDEN_VALIDATION_SCENARIO_CAPABILITIES,
    OWNED_VALIDATION_SCENARIO_CAPABILITIES,
    VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN,
    VALIDATION_SCENARIO_CAPABILITY_OWNED,
    ValidationScenarioCapabilityDecision,
    classify_validation_scenario_capabilities,
    classify_validation_scenario_capability,
)
from .dtos import (
    CANONICAL_VALIDATION_SCENARIOS,
    CANONICAL_VALIDATION_SCENARIO_ADMISSION_STATUSES,
    CANONICAL_VALIDATION_SCENARIO_GROUPS,
    CANONICAL_VALIDATION_SCENARIO_IDS,
    CANONICAL_VALIDATION_SCENARIO_POLICIES,
    CANONICAL_VALIDATION_SCENARIO_REGISTRY,
    CANONICAL_VALIDATION_SCENARIO_SUPPORT_REQUIREMENTS,
    FUTURE_VALIDATION_SCENARIO_IDS,
    OPTIONAL_VALIDATION_SCENARIO_IDS,
    OUT_OF_SCOPE_VALIDATION_SCENARIO_IDS,
    REQUIRED_VALIDATION_SCENARIO_IDS,
    ValidationScenarioDefinition,
    ValidationScenarioEntry,
    ValidationScenarioOwners,
    ValidationScenarioRequest,
    normalize_authority_refs,
    normalize_duration_class_ids,
    normalize_validation_scenario_ids,
    normalize_validation_scenario_metadata,
    validate_canonical_validation_scenario_registry,
    validate_validation_scenario_definition,
    validate_validation_scenario_entry,
    validate_validation_scenario_request,
)
from .lifecycle import (
    TERMINAL_VALIDATION_SCENARIO_LIFECYCLE_STATES,
    VALIDATION_SCENARIO_LIFECYCLE_STATES,
    VALIDATION_SCENARIO_LIFECYCLE_TRANSITIONS,
    can_transition_validation_scenario_state,
    validate_validation_scenario_transition,
)

__all__ = [
    "CANONICAL_VALIDATION_SCENARIOS",
    "CANONICAL_VALIDATION_SCENARIO_ADMISSION_STATUSES",
    "CANONICAL_VALIDATION_SCENARIO_GROUPS",
    "CANONICAL_VALIDATION_SCENARIO_IDS",
    "CANONICAL_VALIDATION_SCENARIO_POLICIES",
    "CANONICAL_VALIDATION_SCENARIO_REGISTRY",
    "CANONICAL_VALIDATION_SCENARIO_SUPPORT_REQUIREMENTS",
    "FORBIDDEN_VALIDATION_SCENARIO_CAPABILITIES",
    "FUTURE_VALIDATION_SCENARIO_IDS",
    "OPTIONAL_VALIDATION_SCENARIO_IDS",
    "OUT_OF_SCOPE_VALIDATION_SCENARIO_IDS",
    "OWNED_VALIDATION_SCENARIO_CAPABILITIES",
    "REQUIRED_VALIDATION_SCENARIO_IDS",
    "TERMINAL_VALIDATION_SCENARIO_LIFECYCLE_STATES",
    "VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN",
    "VALIDATION_SCENARIO_CAPABILITY_OWNED",
    "VALIDATION_SCENARIO_LIFECYCLE_STATES",
    "VALIDATION_SCENARIO_LIFECYCLE_TRANSITIONS",
    "ValidationScenarioCapabilityDecision",
    "ValidationScenarioDefinition",
    "ValidationScenarioEntry",
    "ValidationScenarioOwners",
    "ValidationScenarioRequest",
    "can_transition_validation_scenario_state",
    "classify_validation_scenario_capabilities",
    "classify_validation_scenario_capability",
    "normalize_authority_refs",
    "normalize_duration_class_ids",
    "normalize_validation_scenario_ids",
    "normalize_validation_scenario_metadata",
    "validate_canonical_validation_scenario_registry",
    "validate_validation_scenario_definition",
    "validate_validation_scenario_entry",
    "validate_validation_scenario_request",
    "validate_validation_scenario_transition",
]
