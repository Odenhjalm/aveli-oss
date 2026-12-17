from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "observation_bound",
    "classified",
    "blocked",
    "cancelled",
)

TERMINAL_BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES = frozenset(
    {"classified", "blocked", "cancelled"}
)

BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_TRANSITIONS: Mapping[
    str,
    tuple[str, ...],
] = MappingProxyType(
    {
        "declared": ("registered", "blocked", "cancelled"),
        "registered": ("observation_bound", "blocked", "cancelled"),
        "observation_bound": ("classified", "blocked", "cancelled"),
        "classified": (),
        "blocked": (),
        "cancelled": (),
    }
)


def can_transition_browser_capability_classification_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in (
        BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_TRANSITIONS.get(
            normalized_current,
            (),
        )
    )


def validate_browser_capability_classification_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES:
        raise ValueError(
            "unknown current browser capability classification lifecycle state"
        )
    if normalized_target not in BROWSER_CAPABILITY_CLASSIFICATION_LIFECYCLE_STATES:
        raise ValueError(
            "unknown target browser capability classification lifecycle state"
        )
    if not can_transition_browser_capability_classification_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "browser capability classification lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
