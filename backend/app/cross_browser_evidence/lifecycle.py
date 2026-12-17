from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

CROSS_BROWSER_EVIDENCE_LIFECYCLE_STATES = (
    "declared",
    "acceptance_evidence_bound",
    "metadata_composed",
    "correlated",
    "retained",
    "blocked",
    "cancelled",
)

TERMINAL_CROSS_BROWSER_EVIDENCE_LIFECYCLE_STATES = frozenset(
    {"retained", "blocked", "cancelled"}
)

CROSS_BROWSER_EVIDENCE_LIFECYCLE_TRANSITIONS: Mapping[
    str,
    tuple[str, ...],
] = MappingProxyType(
    {
        "declared": ("acceptance_evidence_bound", "blocked", "cancelled"),
        "acceptance_evidence_bound": (
            "metadata_composed",
            "blocked",
            "cancelled",
        ),
        "metadata_composed": ("correlated", "blocked", "cancelled"),
        "correlated": ("retained", "blocked", "cancelled"),
        "retained": (),
        "blocked": (),
        "cancelled": (),
    }
)


def can_transition_cross_browser_evidence_state(
    current_state: str,
    target_state: str,
) -> bool:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    return normalized_target in (
        CROSS_BROWSER_EVIDENCE_LIFECYCLE_TRANSITIONS.get(
            normalized_current,
            (),
        )
    )


def validate_cross_browser_evidence_transition(
    current_state: str,
    target_state: str,
) -> None:
    normalized_current = str(current_state or "").strip().lower()
    normalized_target = str(target_state or "").strip().lower()
    if normalized_current not in CROSS_BROWSER_EVIDENCE_LIFECYCLE_STATES:
        raise ValueError("unknown current cross-browser evidence lifecycle state")
    if normalized_target not in CROSS_BROWSER_EVIDENCE_LIFECYCLE_STATES:
        raise ValueError("unknown target cross-browser evidence lifecycle state")
    if not can_transition_cross_browser_evidence_state(
        normalized_current,
        normalized_target,
    ):
        raise ValueError(
            "cross-browser evidence lifecycle transition forbidden: "
            f"{normalized_current} -> {normalized_target}"
        )
