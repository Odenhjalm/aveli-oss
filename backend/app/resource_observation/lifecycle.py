from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

RESOURCE_OBSERVATION_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "admission_ready",
    "admitted",
    "observed",
    "blocked",
    "cancelled",
)

TERMINAL_RESOURCE_OBSERVATION_LIFECYCLE_STATES = frozenset(
    {"observed", "blocked", "cancelled"}
)

RESOURCE_OBSERVATION_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("registered", "blocked", "cancelled"),
            "registered": ("admission_ready", "blocked", "cancelled"),
            "admission_ready": ("admitted", "blocked", "cancelled"),
            "admitted": ("observed", "blocked", "cancelled"),
            "observed": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_resource_observation_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in RESOURCE_OBSERVATION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_resource_observation_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in RESOURCE_OBSERVATION_LIFECYCLE_STATES:
        raise ValueError("unknown current resource observation lifecycle state")
    if normalized_target not in RESOURCE_OBSERVATION_LIFECYCLE_STATES:
        raise ValueError("unknown target resource observation lifecycle state")
    if not can_transition_resource_observation_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "resource observation lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
