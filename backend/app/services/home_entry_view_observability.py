from __future__ import annotations

import json
import time
from typing import Any

from ..config import settings
from ..logging_context import get_request_context


def enabled() -> bool:
    return bool(settings.home_entry_view_observability_enabled)


def mark() -> float:
    return time.perf_counter()


def duration_ms(started_at: float) -> float:
    return round((time.perf_counter() - started_at) * 1000, 3)


def emit(
    event: str,
    *,
    duration_ms_value: float | None = None,
    fields: dict[str, Any] | None = None,
) -> None:
    if not enabled():
        return
    context = get_request_context()
    payload: dict[str, Any] = {
        "event": event,
        "request_id": context.get("request_id"),
        "startup_trace_id": context.get("startup_trace_id"),
        "boot_attempt_id": context.get("boot_attempt_id"),
        "startup_session_id": context.get("startup_session_id"),
        "timestamp_ms": round(time.perf_counter() * 1000, 3),
        "clock_source": "python_perf_counter_monotonic_ms",
    }
    if duration_ms_value is not None:
        payload["duration_ms"] = round(duration_ms_value, 3)
    if fields:
        payload.update(
            {key: value for key, value in fields.items() if value is not None}
        )
    # The temporary startup trace intentionally emits standalone JSON lines so
    # browser/frontend events and backend spans can be pasted into one timeline.
    print(json.dumps(payload, ensure_ascii=False), flush=True)
