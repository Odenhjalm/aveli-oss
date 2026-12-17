"""PR.8 Browser Capability Classification.

This package owns browser capability classification identity, taxonomy,
registry, lifecycle, metadata, audit, and in-memory persistence rules only. It
does not execute browsers, admit browsers, produce Acceptance Evidence, compare
browsers, project support, score browsers, or own product truth.
"""

from .capabilities import (
    BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN,
    BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_OWNED,
    FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES,
    OWNED_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES,
    BrowserCapabilityClassificationCapabilityDecision,
    classify_browser_capability_classification_capability,
)
from .dtos import (
    BROWSER_CAPABILITY_CLASSIFICATION_STATES,
    BROWSER_CAPABILITY_SURFACES,
    BrowserCapabilityClassificationEntry,
    BrowserCapabilityClassificationOwners,
    BrowserCapabilityClassificationRequest,
    normalize_browser_capability_classification_metadata,
    validate_browser_capability_classification_entry,
    validate_browser_capability_classification_request,
)
from .lifecycle import (
    BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES,
    TERMINAL_BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES,
    can_transition_browser_capability_classification_state,
    validate_browser_capability_classification_transition,
)
from .registry import (
    BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY,
    BROWSER_CAPABILITY_SURFACE_REGISTRY,
    BrowserCapabilityClassificationDefinition,
    BrowserCapabilitySurfaceDefinition,
)

__all__ = [
    "BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN",
    "BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_OWNED",
    "BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES",
    "BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY",
    "BROWSER_CAPABILITY_CLASSIFICATION_STATES",
    "BROWSER_CAPABILITY_SURFACES",
    "BROWSER_CAPABILITY_SURFACE_REGISTRY",
    "BrowserCapabilityClassificationCapabilityDecision",
    "BrowserCapabilityClassificationDefinition",
    "BrowserCapabilityClassificationEntry",
    "BrowserCapabilityClassificationOwners",
    "BrowserCapabilityClassificationRequest",
    "BrowserCapabilitySurfaceDefinition",
    "FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES",
    "OWNED_BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITIES",
    "TERMINAL_BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES",
    "can_transition_browser_capability_classification_state",
    "classify_browser_capability_classification_capability",
    "normalize_browser_capability_classification_metadata",
    "validate_browser_capability_classification_entry",
    "validate_browser_capability_classification_request",
    "validate_browser_capability_classification_transition",
]
