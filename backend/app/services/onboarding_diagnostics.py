
from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import OrderedDict, deque
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)
_recent: OrderedDict[str, deque[float]] = OrderedDict()


def allow(subject_id: str) -> bool:
    """Per-process abuse bound; no persistent identity store or unbounded cache."""
    now = time.monotonic()
    stamps = _recent.setdefault(subject_id, deque())
    _recent.move_to_end(subject_id)
    while len(_recent) > 4096:
        _recent.popitem(last=False)
    while stamps and now - stamps[0] >= 60:
        stamps.popleft()
    if len(stamps) >= 60:
        return False
    stamps.append(now)
    return True


class OnboardingDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    attempt_id: str = Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
    stage: Literal["membership", "profile"]
    event: Literal[
        "viewed", "notice_loading", "notice_ready", "notice_failed",
        "notice_retry", "submit_started", "submit_succeeded", "submit_failed",
        "view_left",
    ]
    sequence: int = Field(ge=1, le=100)
    elapsed_ms: int = Field(ge=0, le=86_400_000)
    failure: Literal[
        "network", "timeout", "unauthorized", "validation", "server",
        "configuration", "notFound", "unexpected",
    ] | None = None


def record(*, subject_id: str, event: OnboardingDiagnostic) -> None:
    """Best effort: telemetry failure must never change an onboarding result."""
    try:
        subject = str(UUID(subject_id))
        payload = {
            "schema_version": "onboarding_diagnostics_v1",
            "subject_ref": hashlib.sha256(
                ("onboarding-diagnostics-v1:" + subject).encode()
            ).hexdigest(),
            "client_reported": True,
            **event.model_dump(exclude_none=True),
        }
        # Put the bounded payload in the message too: plain production stream
        # formatters discard arbitrary LogRecord extras.
        logger.info("ONBOARDING_DIAGNOSTIC %s", json.dumps(payload, sort_keys=True))
    except Exception:
        # Do not recursively log exception payloads or fail the user's flow.
        pass
