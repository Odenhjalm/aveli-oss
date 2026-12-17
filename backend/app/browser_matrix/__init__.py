"""PR.8 Browser Matrix Foundation.

This package owns browser identity, browser-engine family, browser class,
admission, metadata, lifecycle, and registry rules only. It does not execute
browsers, classify browser behavior, produce evidence, compare evidence, or own
Acceptance Platform truth.
"""

from .capabilities import (
    BROWSER_MATRIX_CAPABILITY_FORBIDDEN,
    BROWSER_MATRIX_CAPABILITY_OWNED,
    FORBIDDEN_BROWSER_MATRIX_CAPABILITIES,
    OWNED_BROWSER_MATRIX_CAPABILITIES,
    BrowserMatrixCapabilityDecision,
    classify_browser_matrix_capabilities,
    classify_browser_matrix_capability,
)
from .dtos import (
    BROWSER_MATRIX_ADMISSION_STATUSES,
    BROWSER_MATRIX_EXPERIMENTAL_STATUSES,
    BROWSER_MATRIX_EXECUTION_CAPABILITIES,
    BROWSER_MATRIX_SUPPORT_POLICIES,
    CANONICAL_BROWSER_CLASSES,
    CANONICAL_BROWSER_ENGINE_FAMILIES,
    CANONICAL_DESKTOP_ENGINE_FAMILIES,
    BrowserMatrixAdmissionRequest,
    BrowserMatrixEntry,
    BrowserMatrixOwners,
    browser_class_for_engine_family,
    normalize_browser_metadata,
    validate_browser_admission_request,
    validate_browser_matrix_entry,
)
from .lifecycle import (
    BROWSER_MATRIX_LIFECYCLE_STATES,
    TERMINAL_BROWSER_MATRIX_LIFECYCLE_STATES,
    can_transition_browser_matrix_state,
    validate_browser_matrix_transition,
)

__all__ = [
    "BROWSER_MATRIX_ADMISSION_STATUSES",
    "BROWSER_MATRIX_CAPABILITY_FORBIDDEN",
    "BROWSER_MATRIX_CAPABILITY_OWNED",
    "BROWSER_MATRIX_EXPERIMENTAL_STATUSES",
    "BROWSER_MATRIX_EXECUTION_CAPABILITIES",
    "BROWSER_MATRIX_LIFECYCLE_STATES",
    "BROWSER_MATRIX_SUPPORT_POLICIES",
    "BrowserMatrixAdmissionRequest",
    "BrowserMatrixCapabilityDecision",
    "BrowserMatrixEntry",
    "BrowserMatrixOwners",
    "CANONICAL_BROWSER_CLASSES",
    "CANONICAL_BROWSER_ENGINE_FAMILIES",
    "CANONICAL_DESKTOP_ENGINE_FAMILIES",
    "FORBIDDEN_BROWSER_MATRIX_CAPABILITIES",
    "OWNED_BROWSER_MATRIX_CAPABILITIES",
    "TERMINAL_BROWSER_MATRIX_LIFECYCLE_STATES",
    "browser_class_for_engine_family",
    "can_transition_browser_matrix_state",
    "classify_browser_matrix_capabilities",
    "classify_browser_matrix_capability",
    "normalize_browser_metadata",
    "validate_browser_admission_request",
    "validate_browser_matrix_entry",
    "validate_browser_matrix_transition",
]
