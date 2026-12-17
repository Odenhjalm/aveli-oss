from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

RELEASE_READINESS_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "admission_ready",
    "admitted",
    "projected",
    "blocked",
    "cancelled",
)

TERMINAL_RELEASE_READINESS_LIFECYCLE_STATES = frozenset(
    {"projected", "blocked", "cancelled"}
)

RELEASE_READINESS_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("registered", "blocked", "cancelled"),
            "registered": ("admission_ready", "blocked", "cancelled"),
            "admission_ready": ("admitted", "blocked", "cancelled"),
            "admitted": ("projected", "blocked", "cancelled"),
            "projected": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_release_readiness_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in RELEASE_READINESS_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_release_readiness_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in RELEASE_READINESS_LIFECYCLE_STATES:
        raise ValueError("unknown current release readiness lifecycle state")
    if normalized_target not in RELEASE_READINESS_LIFECYCLE_STATES:
        raise ValueError("unknown target release readiness lifecycle state")
    if not can_transition_release_readiness_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "release readiness lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
