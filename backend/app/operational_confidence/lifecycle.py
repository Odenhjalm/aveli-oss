from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

OPERATIONAL_CONFIDENCE_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "admission_ready",
    "admitted",
    "composed",
    "blocked",
    "cancelled",
)

TERMINAL_OPERATIONAL_CONFIDENCE_LIFECYCLE_STATES = frozenset(
    {"composed", "blocked", "cancelled"}
)

OPERATIONAL_CONFIDENCE_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("registered", "blocked", "cancelled"),
            "registered": ("admission_ready", "blocked", "cancelled"),
            "admission_ready": ("admitted", "blocked", "cancelled"),
            "admitted": ("composed", "blocked", "cancelled"),
            "composed": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_operational_confidence_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in OPERATIONAL_CONFIDENCE_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_operational_confidence_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in OPERATIONAL_CONFIDENCE_LIFECYCLE_STATES:
        raise ValueError("unknown current operational confidence lifecycle state")
    if normalized_target not in OPERATIONAL_CONFIDENCE_LIFECYCLE_STATES:
        raise ValueError("unknown target operational confidence lifecycle state")
    if not can_transition_operational_confidence_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "operational confidence lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
