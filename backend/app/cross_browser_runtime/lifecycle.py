from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES = (
    "declared",
    "matrix_bound",
    "scheduled",
    "running",
    "completed",
    "failed",
    "blocked",
    "cancelled",
)

TERMINAL_CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES = frozenset(
    {"completed", "failed", "blocked", "cancelled"}
)

CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("matrix_bound", "blocked", "cancelled"),
            "matrix_bound": ("scheduled", "blocked", "cancelled"),
            "scheduled": ("running", "blocked", "cancelled"),
            "running": ("completed", "failed", "blocked", "cancelled"),
            "completed": (),
            "failed": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)

CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES = (
    "scheduled",
    "running",
    "completed",
    "failed",
    "cancelled",
)

TERMINAL_CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES = frozenset(
    {"completed", "failed", "cancelled"}
)

CROSS_BROWSER_EXECUTION_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "scheduled": ("running", "cancelled"),
            "running": ("completed", "failed", "cancelled"),
            "completed": (),
            "failed": (),
            "cancelled": (),
        }
    )
)


def can_transition_cross_browser_orchestration_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_cross_browser_orchestration_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES:
        raise ValueError("unknown current cross-browser orchestration lifecycle state")
    if normalized_target not in CROSS_BROWSER_ORCHESTRATION_LIFECYCLE_STATES:
        raise ValueError("unknown target cross-browser orchestration lifecycle state")
    if not can_transition_cross_browser_orchestration_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "cross-browser orchestration lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )


def can_transition_cross_browser_execution_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in CROSS_BROWSER_EXECUTION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_cross_browser_execution_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES:
        raise ValueError("unknown current cross-browser execution lifecycle state")
    if normalized_target not in CROSS_BROWSER_EXECUTION_LIFECYCLE_STATES:
        raise ValueError("unknown target cross-browser execution lifecycle state")
    if not can_transition_cross_browser_execution_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "cross-browser execution lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
