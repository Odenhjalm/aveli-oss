from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

CONTINUITY_VALIDATION_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "admission_ready",
    "admitted",
    "validated",
    "blocked",
    "cancelled",
)

TERMINAL_CONTINUITY_VALIDATION_LIFECYCLE_STATES = frozenset(
    {"validated", "blocked", "cancelled"}
)

CONTINUITY_VALIDATION_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("registered", "blocked", "cancelled"),
            "registered": ("admission_ready", "blocked", "cancelled"),
            "admission_ready": ("admitted", "blocked", "cancelled"),
            "admitted": ("validated", "blocked", "cancelled"),
            "validated": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_continuity_validation_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in CONTINUITY_VALIDATION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_continuity_validation_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in CONTINUITY_VALIDATION_LIFECYCLE_STATES:
        raise ValueError("unknown current continuity validation lifecycle state")
    if normalized_target not in CONTINUITY_VALIDATION_LIFECYCLE_STATES:
        raise ValueError("unknown target continuity validation lifecycle state")
    if not can_transition_continuity_validation_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "continuity validation lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
