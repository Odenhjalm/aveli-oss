from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

WEBKIT_VALIDATION_LIFECYCLE_STATES = (
    "declared",
    "acceptance_platform_bound",
    "webkit_execution_bound",
    "capability_observed",
    "evidence_hook_attached",
    "cleanup_verified",
    "completed",
    "blocked",
    "cancelled",
)

TERMINAL_WEBKIT_VALIDATION_LIFECYCLE_STATES = frozenset(
    {"completed", "blocked", "cancelled"}
)

WEBKIT_VALIDATION_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("acceptance_platform_bound", "blocked", "cancelled"),
            "acceptance_platform_bound": (
                "webkit_execution_bound",
                "blocked",
                "cancelled",
            ),
            "webkit_execution_bound": (
                "capability_observed",
                "blocked",
                "cancelled",
            ),
            "capability_observed": (
                "evidence_hook_attached",
                "blocked",
                "cancelled",
            ),
            "evidence_hook_attached": (
                "cleanup_verified",
                "blocked",
                "cancelled",
            ),
            "cleanup_verified": ("completed", "blocked", "cancelled"),
            "completed": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_webkit_validation_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in WEBKIT_VALIDATION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_webkit_validation_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in WEBKIT_VALIDATION_LIFECYCLE_STATES:
        raise ValueError("unknown current WebKit validation lifecycle state")
    if normalized_target not in WEBKIT_VALIDATION_LIFECYCLE_STATES:
        raise ValueError("unknown target WebKit validation lifecycle state")
    if not can_transition_webkit_validation_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "WebKit validation lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
