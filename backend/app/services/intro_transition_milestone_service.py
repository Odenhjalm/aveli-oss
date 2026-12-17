from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from ..config import settings
from ..db import pool
from ..repositories import intro_transition_milestones as repo
from . import intro_completion_special_offer_eligibility_service as eligibility_service


from ..observability.unknown_values import observe_unknown_value

logger = logging.getLogger(__name__)

MODE_DISABLED = "disabled"
MODE_DRY_RUN = "dry_run"
MODE_WRITE = "write"

OUTCOME_SKIPPED_DISABLED = "skipped_disabled"
OUTCOME_ELIGIBLE_DRY_RUN = "eligible_dry_run"
OUTCOME_CREATED = "created"
OUTCOME_GENERATION_REPLAYED = "generation_replayed"
OUTCOME_BLOCKED_WRITE_MODE_M2A = "blocked_write_mode_m2a"
OUTCOME_BLOCKED_MISSING_ENROLLMENT_TIME_BASIS = (
    "blocked_missing_enrollment_time_basis"
)
OUTCOME_SKIPPED_NON_INTRO_COURSE = "skipped_non_intro_course"
OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT = "skipped_non_intro_enrollment"
OUTCOME_SKIPPED_NON_FINAL_LESSON = "skipped_non_final_lesson"
OUTCOME_SKIPPED_WINDOW_ANCHOR_LEARNER_OPEN = "skipped_window_anchor_learner_open"
OUTCOME_SKIPPED_LEGACY_OR_CATCHUP_SOURCE = "skipped_legacy_or_catchup_source"
OUTCOME_SKIPPED_UNKNOWN_GRANT_SOURCE = "skipped_unknown_grant_source"
OUTCOME_SKIPPED_UNSUPPORTED_BASIS_QUALITY = "skipped_unsupported_basis_quality"
OUTCOME_SKIPPED_EXISTING_MILESTONE = "skipped_existing_milestone"
OUTCOME_FAILED_CONFLICTING_MILESTONE = "failed_conflicting_milestone"
OUTCOME_GENERATOR_ERROR = "generator_error"
OUTCOME_SKIPPED_EXPIRED_WINDOW = "skipped_expired_window"
OUTCOME_FAILED_MALFORMED_RECONCILIATION_CANDIDATE = (
    "failed_malformed_reconciliation_candidate"
)
OUTCOME_RECONCILIATION_DISCOVERY_ERROR = "reconciliation_discovery_error"

_SOURCE_AUTHORITY_VERSION = "intro_transition_milestone:v1"
_IDEMPOTENCY_VERSION = "intro_transition_milestone:v1"
_TRANSITION_WINDOW = timedelta(days=7)
_RECONCILIATION_BATCH_LIMIT = 100
_ACCEPTED_BASIS_QUALITIES = ("runtime_enrollment", "operator_accepted_historical")
_RECONCILIATION_TRIGGER_SOURCE = "future_flow_reconciliation"
LEARNER_OPEN_SOURCE_QUALITY = "learner_open"
FINAL_LESSON_OPENED_TRIGGER_SOURCE = "final_lesson_opened"
FINAL_LESSON_COMPLETED_TRIGGER_SOURCE = "final_lesson_completed"
_INITIAL_GRANT_SOURCES = frozenset(
    {
        "enrollment_initial_unlock_dual_write",
        # A teacher granting a course by hand seeds initial access exactly the
        # way enrollment does. 600 rows in production carried this and were
        # silently unclassified: the learner finished, and no milestone was
        # ever written. Same meaning, so same treatment.
        "teacher_manual_grant_initial_unlock",
    }
)

# An access row the drip runtime produced. Reaching the final lesson through
# one of these IS the transition event the milestone records.
_RUNTIME_GRANT_SOURCES = frozenset(
    {
        "legacy_uniform_drip_identity_grant",
        "custom_drip_identity_grant",
        # The read path repairing what the worker owed (slot 0141). It calls the
        # same grant authority and grants exactly what the worker would have
        # granted, only sooner and triggered by the learner opening the lesson.
        # A milestone must not depend on WHICH process noticed the lesson was
        # due — that would make the transition contingent on worker health,
        # which is the failure this whole line of work exists to remove.
        "read_path_repair_grant",
    }
)

_REPAIR_GRANT_SOURCES = frozenset(
    {
        "historical_initial_lesson_access_repair",
        "historical_no_drip_late_added_lesson_access_repair",
    }
)

_LEGACY_OR_CATCHUP_GRANT_SOURCES = frozenset(
    {
        "legacy_current_unlock_position_backfill",
        "current_unlock_position_catchup_reconciliation",
    }
)

# The closed set. A value outside it is not a "no", it is a "nobody decided",
# and it must be audible.
_KNOWN_GRANT_SOURCES = (
    _INITIAL_GRANT_SOURCES
    | _RUNTIME_GRANT_SOURCES
    | _REPAIR_GRANT_SOURCES
    | _LEGACY_OR_CATCHUP_GRANT_SOURCES
)


@dataclass(frozen=True)
class MilestoneGenerationResult:
    outcome: str
    mode: str
    trigger_source: str
    intro_enrollment_id: str | None = None
    user_id: str | None = None
    intro_course_id: str | None = None
    lesson_id: str | None = None
    final_lesson_id: str | None = None
    existing_milestone_id: str | None = None
    source_quality: str | None = None
    grant_source: str | None = None
    observed_at: datetime | None = None
    transition_window_started_at: datetime | None = None
    transition_window_ends_at: datetime | None = None
    idempotency_key_hash: str | None = None
    snapshot_hash: str | None = None
    detail: str | None = None

    def log_extra(self) -> dict[str, Any]:
        return {
            key: value.isoformat() if isinstance(value, datetime) else value
            for key, value in asdict(self).items()
            if value is not None
        }


@dataclass(frozen=True)
class FutureFlowReconciliationRunResult:
    mode: str
    completed_at: datetime
    selected_candidate_count: int
    outcome_counts: dict[str, int]
    batch_limit_reached: bool
    oldest_selected_final_access_granted_at: datetime | None
    terminal_failure_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "completed_at": self.completed_at.isoformat(),
            "selected_candidate_count": self.selected_candidate_count,
            "outcome_counts": dict(sorted(self.outcome_counts.items())),
            "batch_limit_reached": self.batch_limit_reached,
            "oldest_selected_final_access_granted_at": (
                self.oldest_selected_final_access_granted_at.isoformat()
                if self.oldest_selected_final_access_granted_at is not None
                else None
            ),
            "terminal_failure_count": self.terminal_failure_count,
        }


def _normalized_mode() -> str:
    mode = str(
        getattr(settings, "intro_transition_milestone_generation_mode", "")
        or MODE_DISABLED
    ).strip().lower()
    if mode in {MODE_DISABLED, MODE_DRY_RUN, MODE_WRITE}:
        return mode
    return MODE_DISABLED


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return aware.astimezone(timezone.utc).isoformat()
    return str(value)


def _json_safe_payload(payload: Any) -> Any:
    encoded = json.dumps(payload, default=_json_default).encode("utf-8")
    return json.loads(encoded.decode("utf-8"))


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _source_quality_for_grant_source(grant_source: str | None) -> str | None:
    normalized = _text(grant_source)
    if normalized in _INITIAL_GRANT_SOURCES:
        return "enrollment_initial_unlock"
    if normalized in _RUNTIME_GRANT_SOURCES:
        return "runtime_grant"
    return None


def _reconciliation_grant_sources() -> tuple[str, ...]:
    return tuple(sorted(_INITIAL_GRANT_SOURCES | _RUNTIME_GRANT_SOURCES))


def _basis_backed_idempotency_hash(
    *,
    candidate: Mapping[str, Any],
    final_lesson_id: str,
    observed_at: datetime,
    grant_source: str,
) -> str:
    return _canonical_hash(
        {
            "idempotency_version": _IDEMPOTENCY_VERSION,
            "user_id": str(candidate["user_id"]),
            "intro_enrollment_id": str(candidate["intro_enrollment_id"]),
            "intro_course_id": str(candidate["intro_course_id"]),
            "basis_id": str(candidate["basis_id"]),
            "basis_course_shape_hash": str(candidate["basis_course_shape_hash"]),
            "final_lesson_id": final_lesson_id,
            "observed_at": observed_at,
            "grant_source": grant_source,
        }
    )


def _list_payload(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, Mapping):
            result.append(dict(item))
    return _json_safe_payload(result)


def _dict_payload(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return _json_safe_payload(dict(value))
    return {}


def _build_basis_backed_payload(
    *,
    candidate: Mapping[str, Any],
    trigger_source: str,
    grant_source: str,
    observed_at: datetime,
    source_quality: str,
) -> dict[str, Any]:
    final_lesson_id = str(candidate["final_lesson_id"])
    final_lesson_position = int(candidate.get("final_lesson_position") or 0)
    final_lesson_snapshot = _dict_payload(
        candidate.get("final_lesson_identity_snapshot")
    )
    required_lesson_snapshot = _list_payload(candidate.get("required_lessons"))
    transition_window_ends_at = observed_at + _TRANSITION_WINDOW
    idempotency_key_hash = _basis_backed_idempotency_hash(
        candidate=candidate,
        final_lesson_id=final_lesson_id,
        observed_at=observed_at,
        grant_source=grant_source,
    )
    source_evidence_snapshot = _json_safe_payload(
        {
            "source_authority": "intro_transition_milestone",
            "source_authority_version": _SOURCE_AUTHORITY_VERSION,
            "trigger_source": trigger_source,
            "source_table": "app.enrollment_lesson_access",
            "user_id": str(candidate["user_id"]),
            "course_id": str(candidate["intro_course_id"]),
            "lesson_id": final_lesson_id,
            "granted_at": observed_at,
            "grant_source": grant_source,
            "basis": {
                "source_authority": "intro_enrollment_lesson_basis",
                "basis_id": str(candidate["basis_id"]),
                "source_authority_version": candidate.get(
                    "basis_source_authority_version"
                ),
                "basis_quality": candidate.get("basis_quality"),
                "course_shape_hash": candidate.get("basis_course_shape_hash"),
                "idempotency_key_hash": candidate.get(
                    "basis_idempotency_key_hash"
                ),
                "source_evidence_snapshot": candidate.get(
                    "basis_source_evidence_snapshot"
                ),
            },
        }
    )
    event_metadata = _json_safe_payload(
        {
            "trigger_source": trigger_source,
            "source_authority_version": _SOURCE_AUTHORITY_VERSION,
            "source_quality": source_quality,
            "grant_source": grant_source,
            "basis_id": str(candidate["basis_id"]),
            "basis_course_shape_hash": candidate.get("basis_course_shape_hash"),
            "idempotency_key_hash": idempotency_key_hash,
        }
    )
    return {
        "user_id": str(candidate["user_id"]),
        "intro_enrollment_id": str(candidate["intro_enrollment_id"]),
        "intro_course_id": str(candidate["intro_course_id"]),
        "final_lesson_id": final_lesson_id,
        "final_lesson_position": final_lesson_position,
        "final_lesson_identity_snapshot": final_lesson_snapshot,
        "enrollment_time_required_lesson_snapshot": required_lesson_snapshot,
        "source_authority_version": _SOURCE_AUTHORITY_VERSION,
        "grant_source": grant_source,
        "source_quality": source_quality,
        "observed_at": observed_at,
        "transition_window_started_at": observed_at,
        "transition_window_ends_at": transition_window_ends_at,
        "idempotency_key_hash": idempotency_key_hash,
        "source_evidence_snapshot": source_evidence_snapshot,
        "event_metadata": event_metadata,
    }


def _milestone_eligibility_payload(
    *,
    candidate: Mapping[str, Any],
    payload: Mapping[str, Any],
    milestone_row: Mapping[str, Any] | None,
) -> dict[str, Any]:
    row = dict(milestone_row or {})
    milestone = dict(payload)
    milestone.update(row)
    milestone_id = (
        _text(row.get("milestone_id"))
        or _text(row.get("id"))
        or _text(candidate.get("existing_milestone_id"))
    )
    if milestone_id is not None:
        milestone["milestone_id"] = milestone_id
    milestone["milestone_idempotency_key_hash"] = (
        _text(row.get("idempotency_key_hash"))
        or _text(payload.get("idempotency_key_hash"))
    )
    milestone["enrollment_user_id"] = _text(candidate.get("user_id"))
    milestone["enrollment_course_id"] = _text(candidate.get("intro_course_id"))
    milestone["enrollment_source"] = _text(candidate.get("enrollment_source"))
    milestone["required_enrollment_source"] = _text(
        candidate.get("required_enrollment_source")
    )
    return milestone


async def _evaluate_milestone_special_offer_eligibility_safely(
    *,
    candidate: Mapping[str, Any],
    payload: Mapping[str, Any],
    milestone_row: Mapping[str, Any] | None,
    conn: Any | None,
    window_override: tuple[datetime, datetime] | None = None,
    accept_all_known_qualities: bool = False,
) -> None:
    milestone = _milestone_eligibility_payload(
        candidate=candidate,
        payload=payload,
        milestone_row=milestone_row,
    )
    try:
        await eligibility_service.evaluate_after_intro_transition_milestone_safely(
            milestone=milestone,
            trigger_source="intro_transition_milestone_runtime",
            # The second opportunity can refer to an operator-approved historical milestone.
            accepted_source_qualities=(
                eligibility_service._MILESTONE_SOURCE_QUALITIES
                if accept_all_known_qualities
                else eligibility_service.MILESTONE_ELIGIBILITY_ACCEPTED_SOURCE_QUALITIES
            ),
            window_override=window_override,
            conn=conn,
        )
    except Exception:
        logger.exception(
            "INTRO_TRANSITION_MILESTONE_SPECIAL_OFFER_ELIGIBILITY_ERROR",
            extra={
                "intro_enrollment_id": _text(
                    milestone.get("intro_enrollment_id")
                ),
                "milestone_id": _text(milestone.get("milestone_id"))
                or _text(milestone.get("id")),
            },
        )


def _result(
    *,
    outcome: str,
    mode: str,
    trigger_source: str,
    candidate: Mapping[str, Any] | None = None,
    lesson_id: str | None = None,
    final_lesson_id: str | None = None,
    existing_milestone_id: str | None = None,
    source_quality: str | None = None,
    grant_source: str | None = None,
    observed_at: datetime | None = None,
    idempotency_key_hash: str | None = None,
    snapshot_hash: str | None = None,
    detail: str | None = None,
) -> MilestoneGenerationResult:
    return MilestoneGenerationResult(
        outcome=outcome,
        mode=mode,
        trigger_source=trigger_source,
        intro_enrollment_id=(
            str(candidate["intro_enrollment_id"])
            if candidate is not None
            and candidate.get("intro_enrollment_id") is not None
            else None
        ),
        user_id=(
            str(candidate["user_id"])
            if candidate is not None and candidate.get("user_id") is not None
            else None
        ),
        intro_course_id=(
            str(candidate["intro_course_id"])
            if candidate is not None
            and candidate.get("intro_course_id") is not None
            else None
        ),
        lesson_id=lesson_id,
        final_lesson_id=final_lesson_id,
        existing_milestone_id=existing_milestone_id,
        source_quality=source_quality,
        grant_source=grant_source,
        observed_at=observed_at,
        transition_window_started_at=observed_at,
        transition_window_ends_at=(
            observed_at + _TRANSITION_WINDOW if observed_at is not None else None
        ),
        idempotency_key_hash=idempotency_key_hash,
        snapshot_hash=snapshot_hash,
        detail=detail,
    )


def _log_result(result: MilestoneGenerationResult) -> None:
    level = (
        logging.ERROR
        if result.outcome
        in {
            OUTCOME_GENERATOR_ERROR,
            OUTCOME_FAILED_CONFLICTING_MILESTONE,
            OUTCOME_FAILED_MALFORMED_RECONCILIATION_CANDIDATE,
        }
        else logging.INFO
    )
    logger.log(
        level,
        "INTRO_TRANSITION_MILESTONE_GENERATION",
        extra=result.log_extra(),
    )


def _load_basis_backed_candidate(
    *,
    intro_enrollment_id: str,
    lesson_id: str | None,
    conn: Any | None,
):
    return repo.load_basis_backed_milestone_candidate(
        intro_enrollment_id=intro_enrollment_id,
        lesson_id=lesson_id,
        conn=conn,
    )


def _mode_block_result(
    *,
    mode: str,
    trigger_source: str,
    intro_enrollment_id: str,
    lesson_id: str | None = None,
) -> MilestoneGenerationResult | None:
    if mode == MODE_DISABLED:
        result = MilestoneGenerationResult(
            outcome=OUTCOME_SKIPPED_DISABLED,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
            lesson_id=lesson_id,
        )
        _log_result(result)
        return result
    return None


def _intro_predicate_result(
    *,
    candidate: Mapping[str, Any] | None,
    mode: str,
    trigger_source: str,
    lesson_id: str | None = None,
) -> MilestoneGenerationResult | None:
    if candidate is None:
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT,
            mode=mode,
            trigger_source=trigger_source,
            lesson_id=lesson_id,
            detail="enrollment_missing",
        )
        _log_result(result)
        return result
    if candidate.get("required_enrollment_source") != "intro":
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_COURSE,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id,
        )
        _log_result(result)
        return result
    if candidate.get("enrollment_source") != "intro":
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id,
        )
        _log_result(result)
        return result
    return None


def _basis_predicate_result(
    *,
    candidate: Mapping[str, Any],
    mode: str,
    trigger_source: str,
    lesson_id: str | None,
) -> MilestoneGenerationResult | None:
    if _text(candidate.get("basis_id")) is None:
        grant_source = _text(candidate.get("trigger_grant_source"))
        result = _result(
            outcome=OUTCOME_BLOCKED_MISSING_ENROLLMENT_TIME_BASIS,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id,
            source_quality=_source_quality_for_grant_source(grant_source),
            grant_source=grant_source,
            detail="missing_intro_enrollment_lesson_basis",
        )
        _log_result(result)
        return result
    if candidate.get("basis_quality") not in _ACCEPTED_BASIS_QUALITIES:
        result = _result(
            outcome=OUTCOME_SKIPPED_UNSUPPORTED_BASIS_QUALITY,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id,
            detail="unsupported_basis_quality",
        )
        _log_result(result)
        return result
    return None


def _source_skip_result(
    *,
    candidate: Mapping[str, Any],
    mode: str,
    trigger_source: str,
    lesson_id: str | None,
    grant_source: str | None,
) -> MilestoneGenerationResult | None:
    if grant_source in _LEGACY_OR_CATCHUP_GRANT_SOURCES or (
        grant_source in _REPAIR_GRANT_SOURCES
    ):
        result = _result(
            outcome=OUTCOME_SKIPPED_LEGACY_OR_CATCHUP_SOURCE,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id,
            grant_source=grant_source,
        )
        _log_result(result)
        return result
    if _source_quality_for_grant_source(grant_source) is None:
        if grant_source not in _KNOWN_GRANT_SOURCES:
            observe_unknown_value(
                surface="intro_transition_milestone.grant_source",
                field="grant_source",
                value=grant_source,
                known_values=_KNOWN_GRANT_SOURCES,
                context={"trigger_source": trigger_source, "lesson_id": lesson_id},
            )
        result = _result(
            outcome=OUTCOME_SKIPPED_UNKNOWN_GRANT_SOURCE,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id,
            grant_source=grant_source,
        )
        _log_result(result)
        return result
    return None


async def evaluate_after_initial_enrollment(
    *,
    intro_enrollment_id: str,
    trigger_source: str,
    trigger_lesson_id: str | None = None,
    conn: Any | None = None,
) -> MilestoneGenerationResult:
    mode = _normalized_mode()
    result = _result(
        outcome=OUTCOME_SKIPPED_WINDOW_ANCHOR_LEARNER_OPEN,
        mode=mode,
        trigger_source=trigger_source,
        lesson_id=trigger_lesson_id,
        detail=f"intro_enrollment_id={intro_enrollment_id}",
    )
    _log_result(result)
    return result


async def _evaluate_basis_backed_candidate(
    *,
    candidate: Mapping[str, Any],
    mode: str,
    trigger_source: str,
    lesson_id: str | None,
    conn: Any | None,
    allow_downstream_eligibility: bool,
    learner_open_observed_at: datetime | None = None,
) -> MilestoneGenerationResult:
    final_lesson_id = _text(candidate.get("final_lesson_id"))
    trigger_access_lesson_id = _text(candidate.get("trigger_lesson_id"))
    if (
        final_lesson_id is None
        or trigger_access_lesson_id is None
        or trigger_access_lesson_id != final_lesson_id
        or candidate.get("final_lesson_unlocked") is not True
    ):
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_FINAL_LESSON,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=lesson_id or trigger_access_lesson_id,
            final_lesson_id=final_lesson_id,
        )
        _log_result(result)
        return result

    grant_source = _text(candidate.get("trigger_grant_source"))
    if learner_open_observed_at is None:
        source_skip = _source_skip_result(
            candidate=candidate,
            mode=mode,
            trigger_source=trigger_source,
            lesson_id=trigger_access_lesson_id,
            grant_source=grant_source,
        )
        if source_skip is not None:
            return source_skip

    observed_at = (
        learner_open_observed_at
        if learner_open_observed_at is not None
        else candidate.get("trigger_granted_at")
    )
    if not isinstance(observed_at, datetime):
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_FINAL_LESSON,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=trigger_access_lesson_id,
            final_lesson_id=final_lesson_id,
            grant_source=grant_source,
            detail="final_access_granted_at_missing",
        )
        _log_result(result)
        return result

    if learner_open_observed_at is not None:
        source_quality: str | None = LEARNER_OPEN_SOURCE_QUALITY
    else:
        source_quality = _source_quality_for_grant_source(grant_source)
    assert source_quality is not None
    payload = _build_basis_backed_payload(
        candidate=candidate,
        trigger_source=trigger_source,
        grant_source=str(grant_source),
        observed_at=observed_at,
        source_quality=source_quality,
    )
    existing_milestone_id = _text(candidate.get("existing_milestone_id"))
    existing_idempotency_key_hash = _text(
        candidate.get("existing_idempotency_key_hash")
    )
    if existing_milestone_id is not None:
        if mode != MODE_WRITE:
            result = _result(
                outcome=OUTCOME_SKIPPED_EXISTING_MILESTONE,
                mode=mode,
                trigger_source=trigger_source,
                candidate=candidate,
                lesson_id=trigger_access_lesson_id,
                final_lesson_id=final_lesson_id,
                existing_milestone_id=existing_milestone_id,
                source_quality=source_quality,
                grant_source=grant_source,
                observed_at=observed_at,
                idempotency_key_hash=payload["idempotency_key_hash"],
                snapshot_hash=_canonical_hash(payload["source_evidence_snapshot"]),
            )
            _log_result(result)
            return result
        if (
            existing_idempotency_key_hash == payload["idempotency_key_hash"]
            or learner_open_observed_at is not None
        ):
            # A repeated learner_open may differ in observed_at and therefore in digest.
            await repo.append_milestone_event(
                milestone_id=existing_milestone_id,
                event_type="generation_replayed",
                idempotency_key_hash=payload["idempotency_key_hash"],
                event_metadata=payload["event_metadata"],
                conn=conn,
            )
            if allow_downstream_eligibility:
                await _evaluate_milestone_special_offer_eligibility_safely(
                    candidate=candidate,
                    payload=payload,
                    milestone_row={
                        "id": existing_milestone_id,
                        "idempotency_key_hash": existing_idempotency_key_hash,
                    },
                    conn=conn,
                    window_override=(
                        (observed_at, observed_at + _TRANSITION_WINDOW)
                        if learner_open_observed_at is not None
                        and isinstance(observed_at, datetime)
                        else None
                    ),
                    accept_all_known_qualities=(
                        learner_open_observed_at is not None
                    ),
                )
            result = _result(
                outcome=OUTCOME_GENERATION_REPLAYED,
                mode=mode,
                trigger_source=trigger_source,
                candidate=candidate,
                lesson_id=trigger_access_lesson_id,
                final_lesson_id=final_lesson_id,
                existing_milestone_id=existing_milestone_id,
                source_quality=source_quality,
                grant_source=grant_source,
                observed_at=observed_at,
                idempotency_key_hash=payload["idempotency_key_hash"],
                snapshot_hash=_canonical_hash(payload["source_evidence_snapshot"]),
            )
            _log_result(result)
            return result
        result = _result(
            outcome=OUTCOME_FAILED_CONFLICTING_MILESTONE,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=trigger_access_lesson_id,
            final_lesson_id=final_lesson_id,
            existing_milestone_id=existing_milestone_id,
            source_quality=source_quality,
            grant_source=grant_source,
            observed_at=observed_at,
            idempotency_key_hash=payload["idempotency_key_hash"],
            detail="existing_milestone_idempotency_hash_mismatch",
        )
        _log_result(result)
        return result

    if mode == MODE_DRY_RUN:
        result = _result(
            outcome=OUTCOME_ELIGIBLE_DRY_RUN,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=trigger_access_lesson_id,
            final_lesson_id=final_lesson_id,
            source_quality=source_quality,
            grant_source=grant_source,
            observed_at=observed_at,
            idempotency_key_hash=payload["idempotency_key_hash"],
            snapshot_hash=_canonical_hash(payload["source_evidence_snapshot"]),
        )
        _log_result(result)
        return result

    status, row = await repo.insert_milestone_if_absent(
        **payload,
        conn=conn,
    )
    if row.get("idempotency_key_hash") != payload["idempotency_key_hash"]:
        result = _result(
            outcome=OUTCOME_FAILED_CONFLICTING_MILESTONE,
            mode=mode,
            trigger_source=trigger_source,
            candidate=candidate,
            lesson_id=trigger_access_lesson_id,
            final_lesson_id=final_lesson_id,
            existing_milestone_id=_text(row.get("id")),
            source_quality=source_quality,
            grant_source=grant_source,
            observed_at=observed_at,
            idempotency_key_hash=payload["idempotency_key_hash"],
            detail="insert_conflict_idempotency_hash_mismatch",
        )
        _log_result(result)
        return result

    if status == "conflict_existing":
        await repo.append_milestone_event(
            milestone_id=str(row["id"]),
            event_type="generation_replayed",
            idempotency_key_hash=payload["idempotency_key_hash"],
            event_metadata=payload["event_metadata"],
            conn=conn,
        )
    if allow_downstream_eligibility:
        await _evaluate_milestone_special_offer_eligibility_safely(
            candidate=candidate,
            payload=payload,
            milestone_row=row,
            conn=conn,
        )
    outcome = (
        OUTCOME_GENERATION_REPLAYED
        if status == "conflict_existing"
        else OUTCOME_CREATED
    )
    result = _result(
        outcome=outcome,
        mode=mode,
        trigger_source=trigger_source,
        candidate=candidate,
        lesson_id=trigger_access_lesson_id,
        final_lesson_id=final_lesson_id,
        existing_milestone_id=(
            _text(row.get("id")) if status == "conflict_existing" else None
        ),
        source_quality=source_quality,
        grant_source=grant_source,
        observed_at=observed_at,
        idempotency_key_hash=payload["idempotency_key_hash"],
        snapshot_hash=_canonical_hash(payload["source_evidence_snapshot"]),
    )
    _log_result(result)
    return result


async def evaluate_after_lesson_access_grant(
    *,
    intro_enrollment_id: str,
    lesson_id: str,
    trigger_source: str,
    conn: Any | None = None,
) -> MilestoneGenerationResult:
    mode = _normalized_mode()
    result = _result(
        outcome=OUTCOME_SKIPPED_WINDOW_ANCHOR_LEARNER_OPEN,
        mode=mode,
        trigger_source=trigger_source,
        lesson_id=lesson_id,
        detail=f"intro_enrollment_id={intro_enrollment_id}",
    )
    _log_result(result)
    return result


async def evaluate_after_final_lesson_opened(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    trigger_source: str,
    observed_at: datetime | None = None,
    conn: Any | None = None,
) -> MilestoneGenerationResult:
    mode = _normalized_mode()
    reference = await repo.get_learner_basis_reference(
        user_id=user_id,
        course_id=course_id,
        conn=conn,
    )
    if reference is None:
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_INTRO_COURSE,
            mode=mode,
            trigger_source=trigger_source,
            lesson_id=lesson_id,
        )
        _log_result(result)
        return result
    intro_enrollment_id = str(reference["intro_enrollment_id"])
    if str(reference.get("final_lesson_id") or "") != str(lesson_id):
        result = _result(
            outcome=OUTCOME_SKIPPED_NON_FINAL_LESSON,
            mode=mode,
            trigger_source=trigger_source,
            lesson_id=lesson_id,
            final_lesson_id=str(reference.get("final_lesson_id") or "") or None,
        )
        _log_result(result)
        return result

    mode_result = _mode_block_result(
        mode=mode,
        trigger_source=trigger_source,
        intro_enrollment_id=intro_enrollment_id,
        lesson_id=lesson_id,
    )
    if mode_result is not None:
        return mode_result

    candidate = await _load_basis_backed_candidate(
        intro_enrollment_id=intro_enrollment_id,
        lesson_id=lesson_id,
        conn=conn,
    )
    intro_result = _intro_predicate_result(
        candidate=candidate,
        mode=mode,
        trigger_source=trigger_source,
        lesson_id=lesson_id,
    )
    if intro_result is not None:
        return intro_result
    assert candidate is not None
    basis_result = _basis_predicate_result(
        candidate=candidate,
        mode=mode,
        trigger_source=trigger_source,
        lesson_id=lesson_id,
    )
    if basis_result is not None:
        return basis_result

    return await _evaluate_basis_backed_candidate(
        candidate=candidate,
        mode=mode,
        trigger_source=trigger_source,
        lesson_id=lesson_id,
        conn=conn,
        allow_downstream_eligibility=True,
        learner_open_observed_at=(
            (observed_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        ),
    )


async def evaluate_after_final_lesson_opened_safely(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    trigger_source: str,
    observed_at: datetime | None = None,
    conn: Any | None = None,
) -> MilestoneGenerationResult:
    """Preserve lesson access even if recording the offer window fails."""
    try:
        result = await evaluate_after_final_lesson_opened(
            user_id=user_id,
            course_id=course_id,
            lesson_id=lesson_id,
            trigger_source=trigger_source,
            observed_at=observed_at,
            conn=conn,
        )
    except Exception:
        logger.exception(
            "INTRO_TRANSITION_FINAL_LESSON_OPEN_TRIGGER_ERROR",
            extra={
                "user_id": user_id,
                "course_id": course_id,
                "lesson_id": lesson_id,
                "trigger_source": trigger_source,
            },
        )
        # Return a typed generator_error on failure.
        result = _result(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=_normalized_mode(),
            trigger_source=trigger_source,
            lesson_id=lesson_id,
            detail="final_lesson_open_trigger_error",
        )
        _log_result(result)
        return result
    # Send the opening message immediately and retain the worker as a fallback.
    if result.outcome in {OUTCOME_CREATED, OUTCOME_GENERATION_REPLAYED}:
        try:
            from . import intro_offer_email_worker

            await intro_offer_email_worker.run_once(batch_size=10)
        except Exception:
            logger.exception(
                "INTRO_TRANSITION_FINAL_LESSON_OPEN_EMAIL_SWEEP_ERROR",
                extra={"user_id": user_id, "lesson_id": lesson_id},
            )
    return result


def _reconciliation_integrity_error(candidate: Mapping[str, Any]) -> str | None:
    required_text_fields = (
        "basis_id",
        "user_id",
        "intro_enrollment_id",
        "intro_course_id",
        "basis_course_shape_hash",
        "basis_source_authority_version",
        "basis_idempotency_key_hash",
        "final_lesson_id",
        "trigger_lesson_id",
        "trigger_grant_source",
    )
    for field in required_text_fields:
        if _text(candidate.get(field)) is None:
            return f"missing_{field}"
    if candidate.get("trigger_lesson_id") != candidate.get("final_lesson_id"):
        return "final_access_lesson_identity_mismatch"
    if candidate.get("final_lesson_unlocked") is not True:
        return "final_access_missing"
    if not isinstance(candidate.get("trigger_granted_at"), datetime):
        return "final_access_granted_at_missing"
    try:
        final_lesson_position = int(candidate.get("final_lesson_position") or 0)
    except (TypeError, ValueError):
        return "final_lesson_position_invalid"
    if final_lesson_position < 1:
        return "final_lesson_position_invalid"
    if not isinstance(candidate.get("final_lesson_identity_snapshot"), Mapping):
        return "final_lesson_identity_snapshot_invalid"
    required_lessons = candidate.get("required_lessons")
    if not isinstance(required_lessons, list) or not required_lessons:
        return "required_lesson_snapshot_invalid"
    final_required_lesson = required_lessons[-1]
    if (
        not isinstance(final_required_lesson, Mapping)
        or _text(final_required_lesson.get("lesson_id"))
        != _text(candidate.get("final_lesson_id"))
    ):
        return "required_lesson_snapshot_final_identity_mismatch"
    return None


def _reconciliation_terminal_result(
    *,
    mode: str,
    candidate: Mapping[str, Any],
    detail: str,
) -> MilestoneGenerationResult:
    result = _result(
        outcome=OUTCOME_FAILED_MALFORMED_RECONCILIATION_CANDIDATE,
        mode=mode,
        trigger_source=_RECONCILIATION_TRIGGER_SOURCE,
        candidate=candidate,
        lesson_id=_text(candidate.get("trigger_lesson_id")),
        final_lesson_id=_text(candidate.get("final_lesson_id")),
        grant_source=_text(candidate.get("trigger_grant_source")),
        observed_at=(
            candidate.get("trigger_granted_at")
            if isinstance(candidate.get("trigger_granted_at"), datetime)
            else None
        ),
        detail=detail,
    )
    _log_result(result)
    return result


async def _evaluate_future_flow_reconciliation_candidate(
    *,
    candidate: Mapping[str, Any],
    mode: str,
    conn: Any,
) -> MilestoneGenerationResult:
    integrity_error = _reconciliation_integrity_error(candidate)
    if integrity_error is not None:
        return _reconciliation_terminal_result(
            mode=mode,
            candidate=candidate,
            detail=integrity_error,
        )

    if candidate.get("basis_quality_accepted") is not True:
        basis_result = _basis_predicate_result(
            candidate=candidate,
            mode=mode,
            trigger_source=_RECONCILIATION_TRIGGER_SOURCE,
            lesson_id=_text(candidate.get("trigger_lesson_id")),
        )
        if basis_result is not None:
            return basis_result
        return _reconciliation_terminal_result(
            mode=mode,
            candidate=candidate,
            detail="basis_quality_acceptance_conflict",
        )

    completed_at = candidate.get("final_lesson_completed_at")
    if not isinstance(completed_at, datetime):
        return _reconciliation_terminal_result(
            mode=mode,
            candidate=candidate,
            detail="final_lesson_completed_at_missing",
        )

    # Ignore completions older than seven days when opening a window.
    if candidate.get("transition_window_active") is not True:
        result = _result(
            outcome=OUTCOME_SKIPPED_EXPIRED_WINDOW,
            mode=mode,
            trigger_source=_RECONCILIATION_TRIGGER_SOURCE,
            candidate=candidate,
            lesson_id=_text(candidate.get("trigger_lesson_id")),
            final_lesson_id=_text(candidate.get("final_lesson_id")),
            detail="transition_window_expired",
        )
        _log_result(result)
        return result

    return await _evaluate_basis_backed_candidate(
        candidate=candidate,
        mode=mode,
        trigger_source=_RECONCILIATION_TRIGGER_SOURCE,
        lesson_id=_text(candidate.get("trigger_lesson_id")),
        conn=conn,
        allow_downstream_eligibility=True,
        learner_open_observed_at=completed_at.astimezone(timezone.utc),
    )


def _finish_reconciliation_run(
    *,
    mode: str,
    selected_candidate_count: int,
    outcome_counts: Counter[str],
    batch_limit: int,
    oldest_selected_final_access_granted_at: datetime | None,
    terminal_failure_count: int,
) -> FutureFlowReconciliationRunResult:
    result = FutureFlowReconciliationRunResult(
        mode=mode,
        completed_at=datetime.now(timezone.utc),
        selected_candidate_count=selected_candidate_count,
        outcome_counts=dict(outcome_counts),
        batch_limit_reached=selected_candidate_count >= batch_limit,
        oldest_selected_final_access_granted_at=(
            oldest_selected_final_access_granted_at
        ),
        terminal_failure_count=terminal_failure_count,
    )
    logger.info(
        "INTRO_TRANSITION_MILESTONE_RECONCILIATION_RUN",
        extra=result.as_dict(),
    )
    return result


_RECONCILIATION_OUTCOME_INSERT = """
    insert into app.intro_transition_reconciliation_outcomes (
        run_started_at,
        run_completed_at,
        mode,
        batch_limit,
        selected_candidate_count,
        processed_count,
        skipped_count,
        terminal_failure_count,
        outcome_counts,
        oldest_selected_final_access_granted_at
    )
    values (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
"""


async def persist_reconciliation_outcome(
    result: FutureFlowReconciliationRunResult,
    *,
    run_started_at: datetime,
    batch_limit: int = _RECONCILIATION_BATCH_LIMIT,
    conn: Any | None = None,
) -> None:
    counts = dict(result.outcome_counts or {})
    processed = int(counts.get(OUTCOME_CREATED, 0)) + int(
        counts.get(OUTCOME_ELIGIBLE_DRY_RUN, 0)
    )
    skipped = sum(
        int(value)
        for key, value in counts.items()
        if str(key).startswith("skipped_")
    )
    params = (
        run_started_at,
        result.completed_at,
        result.mode,
        int(batch_limit),
        int(result.selected_candidate_count),
        processed,
        skipped,
        int(result.terminal_failure_count),
        json.dumps(counts, default=_json_default),
        result.oldest_selected_final_access_granted_at,
    )

    async def _execute(active_conn: Any) -> None:
        async with active_conn.cursor() as cur:
            await cur.execute(_RECONCILIATION_OUTCOME_INSERT, params)

    if conn is not None:
        await _execute(conn)
        return

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        await _execute(active_conn)
        await active_conn.commit()


async def reconcile_future_flow_once(
    *,
    batch_limit: int = _RECONCILIATION_BATCH_LIMIT,
) -> FutureFlowReconciliationRunResult:
    if not 1 <= int(batch_limit) <= _RECONCILIATION_BATCH_LIMIT:
        raise ValueError("reconciliation batch limit must be between 1 and 100")
    batch_limit = int(batch_limit)
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        return _finish_reconciliation_run(
            mode=mode,
            selected_candidate_count=0,
            outcome_counts=Counter({OUTCOME_SKIPPED_DISABLED: 1}),
            batch_limit=batch_limit,
            oldest_selected_final_access_granted_at=None,
            terminal_failure_count=0,
        )

    accepted_grant_sources = _reconciliation_grant_sources()
    try:
        candidates = await repo.list_future_flow_reconciliation_candidates(
            accepted_basis_qualities=_ACCEPTED_BASIS_QUALITIES,
            accepted_grant_sources=accepted_grant_sources,
            batch_limit=batch_limit,
        )
    except Exception:
        logger.exception(
            "INTRO_TRANSITION_MILESTONE_RECONCILIATION_DISCOVERY_ERROR",
            extra={"mode": mode, "batch_limit": batch_limit},
        )
        return _finish_reconciliation_run(
            mode=mode,
            selected_candidate_count=0,
            outcome_counts=Counter({OUTCOME_RECONCILIATION_DISCOVERY_ERROR: 1}),
            batch_limit=batch_limit,
            oldest_selected_final_access_granted_at=None,
            terminal_failure_count=1,
        )

    outcome_counts: Counter[str] = Counter()
    terminal_failure_count = 0
    oldest_selected = next(
        (
            candidate.get("final_lesson_completed_at")
            for candidate in candidates
            if isinstance(candidate.get("final_lesson_completed_at"), datetime)
        ),
        None,
    )
    for candidate_ref in candidates:
        intro_enrollment_id = _text(candidate_ref.get("intro_enrollment_id"))
        if intro_enrollment_id is None:
            result = _reconciliation_terminal_result(
                mode=mode,
                candidate=candidate_ref,
                detail="discovery_candidate_enrollment_identity_missing",
            )
        else:
            try:
                async with pool.connection() as conn:  # type: ignore[attr-defined]
                    async with conn.transaction():  # type: ignore[attr-defined]
                        candidate = (
                            await repo.load_future_flow_reconciliation_candidate(
                                intro_enrollment_id=intro_enrollment_id,
                                accepted_basis_qualities=(
                                    _ACCEPTED_BASIS_QUALITIES
                                ),
                                accepted_grant_sources=accepted_grant_sources,
                                conn=conn,
                            )
                        )
                        result = (
                            await _evaluate_future_flow_reconciliation_candidate(
                                candidate=candidate,
                                mode=mode,
                                conn=conn,
                            )
                        )
            except Exception as exc:
                result = MilestoneGenerationResult(
                    outcome=OUTCOME_GENERATOR_ERROR,
                    mode=mode,
                    trigger_source=_RECONCILIATION_TRIGGER_SOURCE,
                    intro_enrollment_id=intro_enrollment_id,
                    detail=exc.__class__.__name__,
                )
                logger.exception(
                    "INTRO_TRANSITION_MILESTONE_RECONCILIATION_CANDIDATE_ERROR",
                    extra=result.log_extra(),
                )
        outcome_counts[result.outcome] += 1
        if result.outcome in {
            OUTCOME_GENERATOR_ERROR,
            OUTCOME_FAILED_CONFLICTING_MILESTONE,
            OUTCOME_FAILED_MALFORMED_RECONCILIATION_CANDIDATE,
        }:
            terminal_failure_count += 1

    return _finish_reconciliation_run(
        mode=mode,
        selected_candidate_count=len(candidates),
        outcome_counts=outcome_counts,
        batch_limit=batch_limit,
        oldest_selected_final_access_granted_at=oldest_selected,
        terminal_failure_count=terminal_failure_count,
    )


async def evaluate_after_initial_enrollment_safely(
    *,
    intro_enrollment_id: str,
    trigger_source: str,
    trigger_lesson_id: str | None = None,
    conn: Any | None = None,
) -> MilestoneGenerationResult:
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        return await evaluate_after_initial_enrollment(
            intro_enrollment_id=intro_enrollment_id,
            trigger_source=trigger_source,
            trigger_lesson_id=trigger_lesson_id,
            conn=conn,
        )

    try:
        if conn is None:
            return await evaluate_after_initial_enrollment(
                intro_enrollment_id=intro_enrollment_id,
                trigger_source=trigger_source,
                trigger_lesson_id=trigger_lesson_id,
                conn=None,
            )
        async with conn.transaction():  # type: ignore[attr-defined]
            return await evaluate_after_initial_enrollment(
                intro_enrollment_id=intro_enrollment_id,
                trigger_source=trigger_source,
                trigger_lesson_id=trigger_lesson_id,
                conn=conn,
            )
    except Exception as exc:
        result = MilestoneGenerationResult(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
            lesson_id=trigger_lesson_id,
            detail=exc.__class__.__name__,
        )
        logger.exception(
            "INTRO_TRANSITION_MILESTONE_GENERATION_ERROR",
            extra=result.log_extra(),
        )
        return result


async def evaluate_after_lesson_access_grant_safely(
    *,
    intro_enrollment_id: str,
    lesson_id: str,
    trigger_source: str,
    conn: Any | None = None,
) -> MilestoneGenerationResult:
    mode = _normalized_mode()
    if mode == MODE_DISABLED:
        return await evaluate_after_lesson_access_grant(
            intro_enrollment_id=intro_enrollment_id,
            lesson_id=lesson_id,
            trigger_source=trigger_source,
            conn=conn,
        )

    try:
        if conn is None:
            return await evaluate_after_lesson_access_grant(
                intro_enrollment_id=intro_enrollment_id,
                lesson_id=lesson_id,
                trigger_source=trigger_source,
                conn=None,
            )
        async with conn.transaction():  # type: ignore[attr-defined]
            return await evaluate_after_lesson_access_grant(
                intro_enrollment_id=intro_enrollment_id,
                lesson_id=lesson_id,
                trigger_source=trigger_source,
                conn=conn,
            )
    except Exception as exc:
        result = MilestoneGenerationResult(
            outcome=OUTCOME_GENERATOR_ERROR,
            mode=mode,
            trigger_source=trigger_source,
            intro_enrollment_id=intro_enrollment_id,
            lesson_id=lesson_id,
            detail=exc.__class__.__name__,
        )
        logger.exception(
            "INTRO_TRANSITION_MILESTONE_GENERATION_ERROR",
            extra=result.log_extra(),
        )
        return result


__all__ = [
    "FutureFlowReconciliationRunResult",
    "MODE_DISABLED",
    "MODE_DRY_RUN",
    "MODE_WRITE",
    "MilestoneGenerationResult",
    "OUTCOME_BLOCKED_MISSING_ENROLLMENT_TIME_BASIS",
    "OUTCOME_BLOCKED_WRITE_MODE_M2A",
    "OUTCOME_CREATED",
    "OUTCOME_ELIGIBLE_DRY_RUN",
    "OUTCOME_FAILED_CONFLICTING_MILESTONE",
    "OUTCOME_FAILED_MALFORMED_RECONCILIATION_CANDIDATE",
    "OUTCOME_GENERATION_REPLAYED",
    "OUTCOME_GENERATOR_ERROR",
    "OUTCOME_RECONCILIATION_DISCOVERY_ERROR",
    "OUTCOME_SKIPPED_DISABLED",
    "OUTCOME_SKIPPED_EXISTING_MILESTONE",
    "OUTCOME_SKIPPED_EXPIRED_WINDOW",
    "OUTCOME_SKIPPED_LEGACY_OR_CATCHUP_SOURCE",
    "OUTCOME_SKIPPED_NON_FINAL_LESSON",
    "OUTCOME_SKIPPED_NON_INTRO_COURSE",
    "OUTCOME_SKIPPED_NON_INTRO_ENROLLMENT",
    "OUTCOME_SKIPPED_UNKNOWN_GRANT_SOURCE",
    "OUTCOME_SKIPPED_UNSUPPORTED_BASIS_QUALITY",
    "evaluate_after_initial_enrollment",
    "evaluate_after_initial_enrollment_safely",
    "evaluate_after_lesson_access_grant",
    "evaluate_after_lesson_access_grant_safely",
    "reconcile_future_flow_once",
]
