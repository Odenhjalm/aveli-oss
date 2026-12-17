from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

BROWSER_COMPARISON_LIFECYCLE_STATES = (
    "declared",
    "browser_evidence_bound",
    "differences_recorded",
    "completed",
    "blocked",
    "cancelled",
)

TERMINAL_BROWSER_COMPARISON_LIFECYCLE_STATES = frozenset(
    {"completed", "blocked", "cancelled"}
)

BROWSER_COMPARISON_LIFECYCLE_TRANSITIONS: Mapping[
    str,
    tuple[str, ...],
] = MappingProxyType(
    {
        "declared": ("browser_evidence_bound", "blocked", "cancelled"),
        "browser_evidence_bound": (
            "differences_recorded",
            "blocked",
            "cancelled",
        ),
        "differences_recorded": ("completed", "blocked", "cancelled"),
        "completed": (),
        "blocked": (),
        "cancelled": (),
    }
)

SUPPORT_PROJECTION_LIFECYCLE_STATES = (
    "declared",
    "comparison_bound",
    "posture_derived",
    "completed",
    "blocked",
    "cancelled",
)

TERMINAL_SUPPORT_PROJECTION_LIFECYCLE_STATES = frozenset(
    {"completed", "blocked", "cancelled"}
)

SUPPORT_PROJECTION_LIFECYCLE_TRANSITIONS: Mapping[
    str,
    tuple[str, ...],
] = MappingProxyType(
    {
        "declared": ("comparison_bound", "blocked", "cancelled"),
        "comparison_bound": ("posture_derived", "blocked", "cancelled"),
        "posture_derived": ("completed", "blocked", "cancelled"),
        "completed": (),
        "blocked": (),
        "cancelled": (),
    }
)


def can_transition_browser_comparison_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in BROWSER_COMPARISON_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_browser_comparison_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in BROWSER_COMPARISON_LIFECYCLE_STATES:
        raise ValueError("unknown current browser comparison lifecycle state")
    if normalized_target not in BROWSER_COMPARISON_LIFECYCLE_STATES:
        raise ValueError("unknown target browser comparison lifecycle state")
    if not can_transition_browser_comparison_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "browser comparison lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )


def can_transition_support_projection_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in SUPPORT_PROJECTION_LIFECYCLE_TRANSITIONS.get(
        normalized_current,
        (),
    )


def validate_support_projection_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in SUPPORT_PROJECTION_LIFECYCLE_STATES:
        raise ValueError("unknown current support projection lifecycle state")
    if normalized_target not in SUPPORT_PROJECTION_LIFECYCLE_STATES:
        raise ValueError("unknown target support projection lifecycle state")
    if not can_transition_support_projection_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "support projection lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
