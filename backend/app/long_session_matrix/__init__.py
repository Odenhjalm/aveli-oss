"""PR.9 Long Session Matrix Foundation.

This package owns long-session duration identity, duration metadata,
duration lifecycle, scenario identity, scenario registry, validation grouping,
validation admission, scheduling metadata, and validation registry rules only.
It does not execute validation, observe runtime, measure performance, compose
Operational Confidence, project release readiness, or own Acceptance Platform
truth.
"""

from .capabilities import (
    FORBIDDEN_LONG_SESSION_MATRIX_CAPABILITIES,
    LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN,
    LONG_SESSION_MATRIX_CAPABILITY_OWNED,
    OWNED_LONG_SESSION_MATRIX_CAPABILITIES,
    LongSessionMatrixCapabilityDecision,
    classify_long_session_matrix_capabilities,
    classify_long_session_matrix_capability,
)
from .dtos import (
    CANONICAL_LONG_SESSION_CLASSES,
    CANONICAL_LONG_SESSION_CLASS_ADMISSION_STATUSES,
    CANONICAL_LONG_SESSION_SCENARIO_ADMISSION_STATUSES,
    CANONICAL_LONG_SESSION_SCENARIO_GROUPS,
    CANONICAL_LONG_SESSION_SCENARIO_IDS,
    CANONICAL_LONG_SESSION_SCENARIOS,
    CANONICAL_LONG_SESSION_VALIDATION_POLICIES,
    FUTURE_LONG_SESSION_SCENARIO_IDS,
    OPTIONAL_LONG_SESSION_SCENARIO_IDS,
    REQUIRED_LONG_SESSION_SCENARIO_IDS,
    LongSessionMatrixEntry,
    LongSessionMatrixOwners,
    LongSessionMatrixRequest,
    LongSessionScenarioDefinition,
    normalize_long_session_metadata,
    normalize_scenario_ids,
    validate_long_session_matrix_entry,
    validate_long_session_matrix_request,
    validate_long_session_scenario_definition,
)
from .lifecycle import (
    LONG_SESSION_MATRIX_LIFECYCLE_STATES,
    LONG_SESSION_MATRIX_LIFECYCLE_TRANSITIONS,
    TERMINAL_LONG_SESSION_MATRIX_LIFECYCLE_STATES,
    can_transition_long_session_matrix_state,
    validate_long_session_matrix_transition,
)

__all__ = [
    "CANONICAL_LONG_SESSION_CLASSES",
    "CANONICAL_LONG_SESSION_CLASS_ADMISSION_STATUSES",
    "CANONICAL_LONG_SESSION_SCENARIO_ADMISSION_STATUSES",
    "CANONICAL_LONG_SESSION_SCENARIO_GROUPS",
    "CANONICAL_LONG_SESSION_SCENARIO_IDS",
    "CANONICAL_LONG_SESSION_SCENARIOS",
    "CANONICAL_LONG_SESSION_VALIDATION_POLICIES",
    "FORBIDDEN_LONG_SESSION_MATRIX_CAPABILITIES",
    "FUTURE_LONG_SESSION_SCENARIO_IDS",
    "LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN",
    "LONG_SESSION_MATRIX_CAPABILITY_OWNED",
    "LONG_SESSION_MATRIX_LIFECYCLE_STATES",
    "LONG_SESSION_MATRIX_LIFECYCLE_TRANSITIONS",
    "LongSessionMatrixCapabilityDecision",
    "LongSessionMatrixEntry",
    "LongSessionMatrixOwners",
    "LongSessionMatrixRequest",
    "LongSessionScenarioDefinition",
    "OPTIONAL_LONG_SESSION_SCENARIO_IDS",
    "OWNED_LONG_SESSION_MATRIX_CAPABILITIES",
    "REQUIRED_LONG_SESSION_SCENARIO_IDS",
    "TERMINAL_LONG_SESSION_MATRIX_LIFECYCLE_STATES",
    "can_transition_long_session_matrix_state",
    "classify_long_session_matrix_capabilities",
    "classify_long_session_matrix_capability",
    "normalize_long_session_metadata",
    "normalize_scenario_ids",
    "validate_long_session_matrix_entry",
    "validate_long_session_matrix_request",
    "validate_long_session_matrix_transition",
    "validate_long_session_scenario_definition",
]
