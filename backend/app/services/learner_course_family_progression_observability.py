from __future__ import annotations

import logging
from typing import Any, Mapping

from .. import metrics


logger = logging.getLogger(__name__)

EVENT_NAME = "LEARNER_COURSE_FAMILY_PROGRESSION_EVALUATED"

_KNOWN_OUTCOMES = {
    "allowed",
    "blocked",
    "complete_no_destination",
    "not_applicable",
}
_KNOWN_REASON_CODES = {
    "access_source_invalid",
    "already_completed_retry",
    "app_entry_invalid",
    "completion_not_accepted",
    "course_complete_no_successor",
    "membership_invalid",
    "progression_basis_incomplete",
    "source_course_not_in_family",
    "source_lesson_not_final",
    "source_lesson_not_in_source_course",
    "successor_allowed",
    "successor_course_access_denied",
    "successor_course_has_no_lessons",
    "successor_course_not_renderable",
    "successor_not_owned",
    "target_lesson_access_missing",
    "target_lesson_drip_blocked",
    "target_lesson_not_renderable",
}


def _metric_value(value: Any, *, known: set[str], fallback: str) -> str:
    normalized = str(value or "").strip()
    return normalized if normalized in known else fallback


def record_evaluation(outcome: Mapping[str, Any]) -> None:
    outcome_value = _metric_value(
        outcome.get("outcome"),
        known=_KNOWN_OUTCOMES,
        fallback="unknown",
    )
    reason_code = _metric_value(
        outcome.get("reason_code"),
        known=_KNOWN_REASON_CODES,
        fallback="unknown",
    )

    try:
        metrics.learner_course_family_progression_evaluation_total.labels(
            outcome=outcome_value,
            reason_code=reason_code,
        ).inc()
    except Exception:  # pragma: no cover - metrics must not affect runtime
        logger.exception("Learner course-family progression metric failed")

    try:
        logger.info(
            EVENT_NAME,
            extra={
                "event": EVENT_NAME,
                "source_authority": outcome.get("source_authority"),
                "schema_version": outcome.get("schema_version"),
                "policy_version": outcome.get("policy_version"),
                "outcome": outcome_value,
                "reason_code": reason_code,
                "source_course_id": outcome.get("source_course_id"),
                "source_lesson_id": outcome.get("source_lesson_id"),
                "target_course_id": outcome.get("target_course_id"),
                "target_lesson_id": outcome.get("target_lesson_id"),
                "blocked_reason_code": (outcome.get("blocked_reason") or {}).get("code")
                if isinstance(outcome.get("blocked_reason"), Mapping)
                else None,
            },
        )
    except Exception:  # pragma: no cover - logging must not affect runtime
        logger.exception("Learner course-family progression log failed")


__all__ = ["EVENT_NAME", "record_evaluation"]
