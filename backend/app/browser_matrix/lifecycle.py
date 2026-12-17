from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

BROWSER_MATRIX_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "admission_ready",
    "admitted",
    "future",
    "blocked",
    "cancelled",
)

TERMINAL_BROWSER_MATRIX_LIFECYCLE_STATES = frozenset(
    {"admitted", "future", "blocked", "cancelled"}
)

BROWSER_MATRIX_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("registered", "blocked", "cancelled"),
            "registered": ("admission_ready", "blocked", "cancelled"),
            "admission_ready": ("admitted", "future", "blocked", "cancelled"),
            "admitted": (),
            "future": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_browser_matrix_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in BROWSER_MATRIX_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_browser_matrix_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in BROWSER_MATRIX_LIFECYCLE_STATES:
        raise ValueError("unknown current browser matrix lifecycle state")
    if normalized_target not in BROWSER_MATRIX_LIFECYCLE_STATES:
        raise ValueError("unknown target browser matrix lifecycle state")
    if not can_transition_browser_matrix_state(normalized_current, normalized_target):
        raise ValueError(
            "browser matrix lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
