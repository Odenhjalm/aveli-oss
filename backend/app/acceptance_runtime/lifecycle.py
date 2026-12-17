from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

RUNTIME_LIFECYCLE_STATES = (
    "declared",
    "context_bound",
    "capability_checked",
    "orchestration_ready",
    "coordination_open",
    "coordination_paused",
    "coordination_closed",
    "blocked",
    "cancelled",
)

TERMINAL_RUNTIME_LIFECYCLE_STATES = frozenset(
    {"coordination_closed", "blocked", "cancelled"}
)

RUNTIME_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "declared": ("context_bound", "blocked", "cancelled"),
        "context_bound": ("capability_checked", "blocked", "cancelled"),
        "capability_checked": ("orchestration_ready", "blocked", "cancelled"),
        "orchestration_ready": ("coordination_open", "blocked", "cancelled"),
        "coordination_open": (
            "coordination_paused",
            "coordination_closed",
            "blocked",
            "cancelled",
        ),
        "coordination_paused": (
            "coordination_open",
            "coordination_closed",
            "blocked",
            "cancelled",
        ),
        "coordination_closed": (),
        "blocked": (),
        "cancelled": (),
    }
)


def can_transition_runtime_state(current_state: str, target_state: str) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in RUNTIME_LIFECYCLE_TRANSITIONS.get(
        normalized_current, ()
    )


def validate_runtime_transition(current_state: str, target_state: str) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in RUNTIME_LIFECYCLE_STATES:
        raise ValueError("unknown current runtime lifecycle state")
    if normalized_target not in RUNTIME_LIFECYCLE_STATES:
        raise ValueError("unknown target runtime lifecycle state")
    if not can_transition_runtime_state(normalized_current, normalized_target):
        raise ValueError(
            f"runtime lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
