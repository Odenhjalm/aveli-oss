from __future__ import annotations

import logging
import threading
from typing import Any, Iterable

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_counts: dict[tuple[str, str], int] = {}


def observe_unknown_value(
    *,
    surface: str,
    field: str,
    value: Any,
    known_values: Iterable[Any],
    context: dict[str, Any] | None = None,
) -> None:
    """Record and log that `value` fell outside the closed set for `field`.

    Callers keep whatever safe default they had. This adds the noise, nothing
    else — it never raises, because an observability helper that can break a
    caller is a worse bug than the one it reports.
    """
    try:
        normalized = "" if value is None else str(value)
        key = (surface, normalized)
        with _lock:
            _counts[key] = _counts.get(key, 0) + 1
            occurrences = _counts[key]
        logger.warning(
            "UNKNOWN_VALUE_OBSERVED",
            extra={
                "surface": surface,
                "field": field,
                "unknown_value": normalized,
                "known_values": sorted(str(item) for item in known_values),
                "occurrences": occurrences,
                **(context or {}),
            },
        )
    except Exception:  # pragma: no cover - never break a caller
        logger.exception("Failed to record an unknown value observation")


def get_unknown_value_counts() -> dict[str, dict[str, int]]:
    """Per-surface counts of unrecognised values seen in this process."""
    with _lock:
        snapshot = dict(_counts)
    grouped: dict[str, dict[str, int]] = {}
    for (surface, value), count in snapshot.items():
        grouped.setdefault(surface, {})[value] = count
    return grouped


def reset_unknown_value_counts() -> None:
    """Test-only."""
    with _lock:
        _counts.clear()


__all__ = [
    "get_unknown_value_counts",
    "observe_unknown_value",
    "reset_unknown_value_counts",
]
