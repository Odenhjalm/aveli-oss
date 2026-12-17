from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

CHROMIUM_VALIDATION_LIFECYCLE_STATES = (
    "declared",
    "acceptance_platform_bound",
    "chromium_execution_bound",
    "capability_observed",
    "evidence_hook_attached",
    "cleanup_verified",
    "completed",
    "blocked",
    "cancelled",
)

TERMINAL_CHROMIUM_VALIDATION_LIFECYCLE_STATES = frozenset(
    {"completed", "blocked", "cancelled"}
)

CHROMIUM_VALIDATION_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("acceptance_platform_bound", "blocked", "cancelled"),
            "acceptance_platform_bound": (
                "chromium_execution_bound",
                "blocked",
                "cancelled",
            ),
            "chromium_execution_bound": (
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


def can_transition_chromium_validation_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in CHROMIUM_VALIDATION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_chromium_validation_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in CHROMIUM_VALIDATION_LIFECYCLE_STATES:
        raise ValueError("unknown current Chromium validation lifecycle state")
    if normalized_target not in CHROMIUM_VALIDATION_LIFECYCLE_STATES:
        raise ValueError("unknown target Chromium validation lifecycle state")
    if not can_transition_chromium_validation_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "Chromium validation lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
