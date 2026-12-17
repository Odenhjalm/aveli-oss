"""PR.8 Cross-Browser Runtime Orchestration.

This package owns cross-browser execution identity, scheduling, sequencing,
lifecycle, coordination, and execution registry rules only. It delegates the
actual two-party acceptance flow to the canonical PR.7 runner. It does not
classify browser behavior, produce evidence, compare evidence, decide support,
or own Acceptance Platform truth.
"""

from .capabilities import (
    CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN,
    CROSS_BROWSER_ORCHESTRATION_CAPABILITY_OWNED,
    FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES,
    OWNED_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES,
    CrossBrowserOrchestrationCapabilityDecision,
    classify_cross_browser_orchestration_capability,
)
from .dtos import (
    CROSS_BROWSER_EXECUTION_OUTCOMES,
    CROSS_BROWSER_EXECUTION_POLICIES,
    CROSS_BROWSER_PARALLEL_POLICIES,
    CANONICAL_PR8_BROWSER_EXECUTION_ORDER,
    CrossBrowserExecutionDelegateResult,
    CrossBrowserExecutionRecord,
    CrossBrowserOrchestrationContext,
    CrossBrowserOrchestrationOwners,
    normalize_cross_browser_orchestration_metadata,
    validate_cross_browser_execution_record,
    validate_cross_browser_orchestration_context,
)
from .lifecycle import (
    CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES,
    CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES,
    TERMINAL_CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES,
    TERMINAL_CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES,
    can_transition_cross_browser_execution_state,
    can_transition_cross_browser_orchestration_state,
    validate_cross_browser_execution_transition,
    validate_cross_browser_orchestration_transition,
)

__all__ = [
    "CANONICAL_PR8_BROWSER_EXECUTION_ORDER",
    "CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES",
    "CROSS_BROWSER_EXECUTION_OUTCOMES",
    "CROSS_BROWSER_EXECUTION_POLICIES",
    "CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN",
    "CROSS_BROWSER_ORCHESTRATION_CAPABILITY_OWNED",
    "CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES",
    "CROSS_BROWSER_PARALLEL_POLICIES",
    "CrossBrowserExecutionDelegateResult",
    "CrossBrowserExecutionRecord",
    "CrossBrowserOrchestrationCapabilityDecision",
    "CrossBrowserOrchestrationContext",
    "CrossBrowserOrchestrationOwners",
    "FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES",
    "OWNED_CROSS_BROWSER_ORCHESTRATION_CAPABILITIES",
    "TERMINAL_CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES",
    "TERMINAL_CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES",
    "can_transition_cross_browser_execution_state",
    "can_transition_cross_browser_orchestration_state",
    "classify_cross_browser_orchestration_capability",
    "normalize_cross_browser_orchestration_metadata",
    "validate_cross_browser_execution_record",
    "validate_cross_browser_execution_transition",
    "validate_cross_browser_orchestration_context",
    "validate_cross_browser_orchestration_transition",
]
