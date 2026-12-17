"""Acceptance Runtime Harness DTOs and rules.

SAF.6 owns runtime coordination infrastructure only. This package is not a
trace executor and is intentionally not mounted as an API surface.
"""

from .capabilities import (
    OWNED_RUNTIME_CAPABILITIES,
    RUNTIME_CAPABILITY_FORBIDDEN,
    RUNTIME_CAPABILITY_SUPPORTED,
    RuntimeCapabilityClassification,
    classify_runtime_capability,
    classify_runtime_capabilities,
)
from .dtos import (
    ACCEPTED_RUNTIME_ENVIRONMENT_CLASSES,
    ACCEPTED_TRACE_CLASSES,
    FORBIDDEN_RUNTIME_ENVIRONMENT_CLASSES,
    AcceptanceRuntimeContext,
    RuntimeAuthorityReferences,
    normalize_runtime_metadata,
    validate_runtime_context,
)
from .lifecycle import (
    RUNTIME_LIFECYCLE_STATES,
    TERMINAL_RUNTIME_LIFECYCLE_STATES,
    can_transition_runtime_state,
    validate_runtime_transition,
)

__all__ = [
    "ACCEPTED_RUNTIME_ENVIRONMENT_CLASSES",
    "ACCEPTED_TRACE_CLASSES",
    "FORBIDDEN_RUNTIME_ENVIRONMENT_CLASSES",
    "OWNED_RUNTIME_CAPABILITIES",
    "RUNTIME_CAPABILITY_FORBIDDEN",
    "RUNTIME_CAPABILITY_SUPPORTED",
    "RUNTIME_LIFECYCLE_STATES",
    "TERMINAL_RUNTIME_LIFECYCLE_STATES",
    "AcceptanceRuntimeContext",
    "RuntimeAuthorityReferences",
    "RuntimeCapabilityClassification",
    "can_transition_runtime_state",
    "classify_runtime_capabilities",
    "classify_runtime_capability",
    "normalize_runtime_metadata",
    "validate_runtime_context",
    "validate_runtime_transition",
]
