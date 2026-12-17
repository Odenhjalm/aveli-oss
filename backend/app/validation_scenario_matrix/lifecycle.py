from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

VALIDATION_SCENARIO_LIFECYCLE_STATES = (
    "declared",
    "registered",
    "admission_ready",
    "admitted",
    "future",
    "out_of_scope",
    "blocked",
    "cancelled",
)

TERMINAL_VALIDATION_SCENARIO_LIFECYCLE_STATES = frozenset(
    {"admitted", "future", "out_of_scope", "blocked", "cancelled"}
)

VALIDATION_SCENARIO_LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = (
    MappingProxyType(
        {
            "declared": ("registered", "blocked", "cancelled"),
            "registered": ("admission_ready", "blocked", "cancelled"),
            "admission_ready": (
                "admitted",
                "future",
                "out_of_scope",
                "blocked",
                "cancelled",
            ),
            "admitted": (),
            "future": (),
            "out_of_scope": (),
            "blocked": (),
            "cancelled": (),
        }
    )
)


def can_transition_validation_scenario_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in VALIDATION_SCENARIO_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_validation_scenario_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in VALIDATION_SCENARIO_LIFECYCLE_STATES:
        raise ValueError("unknown current validation scenario lifecycle state")
    if normalized_target not in VALIDATION_SCENARIO_LIFECYCLE_STATES:
        raise ValueError("unknown target validation scenario lifecycle state")
    if not can_transition_validation_scenario_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "validation scenario lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
