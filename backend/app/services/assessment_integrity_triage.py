"""Private DIPL-INTEGRITY-TRIAGE diagnostics, never a repair or grading path.

Importing this module does not load application settings or open a connection.
The caller owns local execution authority; the supplied actor must also be an
existing active admin. This is not a new production authentication mechanism.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any
from uuid import UUID, uuid4


ROUTINE = "DIPL-INTEGRITY-TRIAGE"
VIOLATION_CLASSES = frozenset({
    "structure", "membership", "source_reference", "bank_hash", "seal",
    "attempt_binding", "historical_result", "unclassified_integrity",
})
logger = logging.getLogger(__name__)


class IntegrityTriageRefused(RuntimeError):
    """A closed safe reason, with no caller or database content."""


def _uuid(value: object) -> str | None:
    try:
        return str(UUID(str(value))) if value is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _valid_digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def record_integrity_refusal(
    *, operation: str, violation_class: str, assessment_id: object = None,
    version_id: object = None, attempt_id: object = None,
    before_state_sha256: str | None = None,
) -> str:
    """Return the neutral correlation and emit only closed, redacted metadata."""
    correlation_id = str(uuid4())
    record = {
        "routine": ROUTINE, "correlation_id": correlation_id,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "operation": operation if operation in {"start", "submit", "result"} else "unknown",
        "violation_class": violation_class if violation_class in VIOLATION_CLASSES else "unclassified_integrity",
        "assessment_id": _uuid(assessment_id), "version_id": _uuid(version_id),
        "attempt_id": _uuid(attempt_id),
        "before_state_sha256": before_state_sha256 if _valid_digest(before_state_sha256) else None,
        "status": "awaiting_operator_triage", "escalation_owner": "person:owner",
    }
    logger.warning("assessment_integrity_refused %s", json.dumps(record, sort_keys=True),
                   extra={"integrity_incident": record})
    return correlation_id


def _rows(conn: Any, query: str, params: tuple = ()) -> list[dict[str, Any]]:
    from psycopg.rows import dict_row
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return list(cur.fetchall())


def _state(conn: Any, version_id: str, attempt_id: str | None) -> dict[str, Any]:
    # Include all temporal/result facts from which cooldown is derived, and all
    # terminal/credential evidence. Nothing from this private snapshot is emitted
    # as raw learner data; only its digest and bounded facts leave the function.
    return {
        "attempt": _rows(conn, "select * from app.assessment_attempts where id=%s", (attempt_id,)),
        "closure": _rows(conn, "select * from app.assessment_attempt_closures where attempt_id=%s", (attempt_id,)),
        "attempt_state": _rows(
            conn, "select * from app.assessment_diploma_attempt_states where attempt_id=%s", (attempt_id,)
        ),
        "conduct": _rows(conn, "select * from app.assessment_conduct_acceptances where attempt_id=%s", (attempt_id,)),
        "commands": _rows(
            conn,
            "select * from app.assessment_attempt_commands where attempt_id=%s order by user_id,command_id",
            (attempt_id,),
        ),
        "credential": _rows(conn, "select * from app.credentials where assessment_attempt_id=%s", (attempt_id,)),
        "retirement": _rows(
            conn, "select * from app.assessment_version_retirements where version_id=%s", (version_id,)
        ),
    }


def _runtime_identity() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    relative = (
        "app/services/assessment_integrity_triage.py",
        "app/services/assessment_question_validation.py",
        "app/services/assessment_attempt_service.py",
        "app/services/assessment_attempt_lifecycle_service.py",
        "app/services/credential_conduct_service.py",
        "app/assessment_sources.py",
        "app/repositories/assessments.py",
        "app/services/text_catalog_service.py",
    )
    hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in relative}
    return {"format": "source-files-sha256-v1", "files": hashes, "sha256": _digest(hashes)}


def _source_structure(question: dict[str, Any], lesson_ids: list[str] | None) -> bool:
    from ..assessment_sources import canonical_source_lesson_id

    source = question.get("source_block_ref")
    if source == {}:
        return True
    lesson_id = canonical_source_lesson_id(source)
    if not isinstance(source, dict) or lesson_id is None:
        return False
    if lesson_ids is not None and lesson_id not in lesson_ids:
        return False
    indices = [source[name] for name in ("block", "block_index") if name in source]
    if any(type(index) is not int or index < 0 for index in indices):
        return False
    if len(set(indices)) > 1:
        return False
    if "block_id" in source and (not isinstance(source["block_id"], str) or not source["block_id"].strip()):
        return False
    return bool(indices) or "block_id" in source


def _seal_disposition(*, protocol_enforced: bool, header_present: bool,
                      seal_status: str, published_required: bool) -> str:
    """A future seal obligation is not proof that a legacy bank is corrupt."""
    if not published_required:
        return "draft"
    if seal_status == "match":
        return "verified"
    if not header_present and not protocol_enforced:
        return "legacy_unverified"
    return "violation"


def inspect_integrity(
    conn: Any, *, operator_user_id: object, correlation_id: object,
    assessment_id: object, version_id: object, attempt_id: object = None,
    aveli_version: int | None = None, expected_state_sha256: str | None = None,
) -> dict[str, Any]:
    from psycopg.pq import TransactionStatus
    from backend.bootstrap.baseline_v2 import _schema_fingerprint
    from .assessment_question_validation import AssessmentQuestionValidationError, validate_bank
    from .text_catalog_service import ASSESSMENT_LEARNER_BUNDLE_ID, DEFAULT_LOCALE, get_bundle

    identifiers = [operator_user_id, correlation_id, assessment_id, version_id]
    if any(_uuid(value) is None for value in identifiers) or (attempt_id is not None and _uuid(attempt_id) is None):
        raise IntegrityTriageRefused("invalid_identity")
    actor, correlation, assessment, version = [_uuid(value) for value in identifiers]
    attempt_id = _uuid(attempt_id)
    if aveli_version is not None and (type(aveli_version) is not int or aveli_version < 1):
        raise IntegrityTriageRefused("invalid_aveli_version")
    if expected_state_sha256 is not None and not _valid_digest(expected_state_sha256):
        raise IntegrityTriageRefused("invalid_expected_state_hash")
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise IntegrityTriageRefused("idle_connection_required")
    with conn.transaction():
        conn.execute("set transaction isolation level repeatable read read only")
        actors = _rows(
            conn, "select role,onboarding_state,deletion_state from app.auth_subjects where user_id=%s", (actor,)
        )
        if not actors or actors[0] != {"role": "admin", "onboarding_state": "completed", "deletion_state": "active"}:
            raise IntegrityTriageRefused("active_operator_required")
        controls = _rows(
            conn, "select protocol_version,enforced_at from app.assessment_attempt_protocol_control where id=1"
        )
        if len(controls) != 1:
            raise IntegrityTriageRefused("protocol_state_missing")
        protocol_enforced = controls[0]["enforced_at"] is not None
        protocol = {"version": controls[0]["protocol_version"],
                    "phase": "enforced" if protocol_enforced else "passive",
                    "enforced_at": controls[0]["enforced_at"].isoformat() if protocol_enforced else None}
        versions = _rows(conn, """select v.*, a.scope, a.status as placement_status, a.course_family_id,
                a.served_question_count from app.assessment_versions v
                join app.assessments a on a.id=v.assessment_id where v.id=%s and a.id=%s""", (version, assessment))
        if len(versions) != 1:
            raise IntegrityTriageRefused("assessment_version_mismatch")
        bank = versions[0]
        before = _state(conn, version, attempt_id)
        attempt = before["attempt"][0] if before["attempt"] else None
        if attempt_id and (not attempt or str(attempt["version_id"]) != version):
            raise IntegrityTriageRefused("attempt_version_mismatch")
        questions = _rows(
            conn, "select * from app.assessment_questions where version_id=%s order by position,id", (version,)
        )
        keys = {
            str(row["question_id"]): row["correct"]
            for row in _rows(
                conn,
                (
                    'select k.* from app.assessment_answer_keys k '
                    'join app.assessment_questions q on q.id=k.question_id '
                    'where q.version_id=%s'
                ),
                (version,),
            )
        }
        violations: set[str] = set()
        incomplete: set[str] = set()
        try:
            validate_bank(scope=bank["scope"], bank_authority="teacher", questions=questions, answer_keys=keys)
        except AssessmentQuestionValidationError:
            violations.add("structure")
        published = bank["published_at"] is not None
        lesson_ids = [str(value) for value in bank["lesson_ids"] or []] if published else None
        if any(not _source_structure(question, lesson_ids) for question in questions):
            violations.add("source_reference")
        incomplete.add("historical_source_content_not_reconstructed")
        bank_hash_status = "unpublished"
        if published:
            from ..repositories.assessments import _question_bank_hash
            observed_bank_hash = _question_bank_hash(questions, keys)
            bank_hash_status = "match" if bank["question_bank_hash"] == observed_bank_hash else "mismatch"
            if bank_hash_status == "mismatch":
                violations.add("bank_hash")
            if not questions:
                violations.add("membership")
            if any(question.get("authored_by_authority") != "teacher"
                   or str(question["version_id"]) != version
                   or question.get("approved_at") is None or question.get("approved_by") is None
                   for question in questions):
                violations.add("membership")
        served = [str(value) for value in attempt["served_question_ids"]] if attempt else []
        teacher_ids = {str(question["id"]) for question in questions}
        # Resolve every served ID independently so cross-bank identity collisions
        # and wrong teacher versions cannot masquerade as a missing Aveli key.
        served_teacher_questions = (
            _rows(
                conn, "select * from app.assessment_questions where id=any(%s::uuid[]) order by position,id", (served,)
            )
            if attempt
            else []
        )
        aveli_questions = (
            _rows(
                conn,
                "select * from app.aveli_conduct_questions where id=any(%s::uuid[]) order by position,id",
                (served,),
            )
            if attempt
            else []
        )
        inferred_versions = {row["version"] for row in aveli_questions}
        if aveli_version is not None and attempt and inferred_versions != {aveli_version}:
            raise IntegrityTriageRefused("aveli_version_mismatch")
        if len(inferred_versions) > 1:
            violations.add("attempt_binding")
        selected_aveli_version = aveli_version or (
            next(iter(inferred_versions)) if len(inferred_versions) == 1 else None
        )
        if attempt:
            aveli_ids = {str(question["id"]) for question in aveli_questions}
            if (any(str(question["version_id"]) != version for question in served_teacher_questions)
                    or {str(question["id"]) for question in served_teacher_questions} & aveli_ids):
                violations.add("membership")
            if (len(served) != len(set(served)) or attempt["question_count"] != len(served)
                    or any((qid in teacher_ids) + (qid in aveli_ids) != 1 for qid in served)):
                violations.add("membership")
            # Match _keys_for's saved-draw boundary, independently of today's
            # served_question_count, family size or publication requirements.
            teacher_served = teacher_ids.intersection(served)
            if ((bank["scope"] == "family" and not 20 <= len(teacher_served) <= 25)
                    or (bank["scope"] != "family" and (len(served) != 5 or aveli_ids))):
                violations.add("membership")
            if bank["scope"] != "family" and aveli_ids:
                violations.add("attempt_binding")
            if not published:
                violations.add("attempt_binding")
            if bank["scope"] == "family":
                if protocol_enforced or before["attempt_state"]:
                    from .assessment_attempt_lifecycle_service import binding_is_valid

                    registered = before["attempt_state"][0] if before["attempt_state"] else None
                    acceptance = before["conduct"][0] if before["conduct"] else None
                    closure = before["closure"][0] if before["closure"] else None
                    command = next((row for row in before["commands"]
                                    if registered and str(row["user_id"]) == str(attempt["user_id"])
                                    and str(row["command_id"]) == str(registered["registration_ref"])), None)
                    if not binding_is_valid(attempt=attempt, assessment=bank, version=bank,
                                            state=registered, acceptance=acceptance, closure=closure, command=command):
                        violations.add("attempt_binding")
                else:
                    # Passive legacy adoption is an explicit future act. Its
                    # absence alone is not evidence of a corrupt immutable bank.
                    incomplete.add("attempt_binding_not_yet_adopted")
        seal_status = "not_observed"
        teacher_invalid = bool(violations)
        aveli_invalid = False
        aveli_published = False
        aveli_bank: list[dict[str, Any]] = []
        aveli_keys: dict[str, Any] = {}
        seal = []
        if selected_aveli_version is not None:
            if bank["scope"] != "family":
                raise IntegrityTriageRefused("aveli_requires_family")
            aveli_bank = _rows(
                conn,
                "select * from app.aveli_conduct_questions where version=%s order by position,id",
                (selected_aveli_version,),
            )
            if attempt and {str(row["id"]) for row in aveli_bank} != {str(row["id"]) for row in aveli_questions}:
                violations.add("membership")
                aveli_invalid = True
            aveli_keys = {
                str(row["question_id"]): row["correct"]
                for row in _rows(
                    conn,
                    (
                        'select k.* from app.aveli_conduct_answer_keys k join app.aveli_conduct_questions q on '
                        'q.id=k.question_id where q.version=%s'
                    ),
                    (selected_aveli_version,),
                )
            }
            try:
                validate_bank(scope="family", bank_authority="aveli", questions=aveli_bank, answer_keys=aveli_keys)
            except AssessmentQuestionValidationError:
                violations.add("structure")
                aveli_invalid = True
            aveli_published = any(row["status"] == "published" for row in aveli_bank)
            seal = _rows(
                conn, "select * from app.aveli_conduct_bank_versions where version=%s", (selected_aveli_version,)
            )
            if not aveli_bank and not seal:
                raise IntegrityTriageRefused("aveli_version_missing")
            actual_hash = conn.execute("select app.aveli_bank_hash_v1(%s)", (selected_aveli_version,)).fetchone()[0]
            seal_status = "unsealed"
            if seal and seal[0]["status"] == "published":
                matched = (str(seal[0]["bank_hash"]) == actual_hash
                           and [str(qid) for qid in seal[0]["question_ids"]] == [str(row["id"]) for row in aveli_bank]
                           and all(row["status"] == "published" for row in aveli_bank))
                seal_status = "match" if matched else "mismatch"
            seal_disposition = _seal_disposition(
                protocol_enforced=protocol_enforced, header_present=bool(seal),
                seal_status=seal_status,
                published_required=bool(attempt or aveli_published or (seal and seal[0]["status"] == "published")),
            )
            if seal_disposition == "violation":
                violations.add("seal")
                aveli_invalid = True
            elif seal_disposition == "legacy_unverified":
                seal_status = "not_yet_verified"
                incomplete.add("aveli_seal_not_yet_adopted")
        elif attempt and bank["scope"] == "family":
            violations.add("attempt_binding")
        state = (
            "submitted"
            if attempt and attempt["submitted_at"]
            else "closed"
            if before["closure"]
            else "open"
            if attempt
            else "no_attempt"
        )
        if state == "submitted" and (
            attempt["correct_count"] is None
            or attempt["passed"] is None
            or (bank["scope"] == "family" and attempt["passed"] and not before["credential"])
        ):
            violations.add("historical_result")
        if attempt and any(str(row["assessment_version_id"]) != version
                           or row["user_id"] != attempt["user_id"]
                           or row["course_family_id"] != bank["course_family_id"]
                           for row in before["credential"]):
            violations.add("historical_result")
        if state == "submitted":
            diagnosis, owner, action = (
                "historical_result_preserved",
                "backend_maintainer",
                "investigate_read_path_without_regrading",
            )
        elif before["retirement"]:
            diagnosis, owner, action = (
                "real_version_retirement",
                "system_operator",
                "follow_sl10_sl24_with_existing_retirement_reference",
            )
        elif violations and ((teacher_invalid and published) or (aveli_invalid and aveli_published) or attempt):
            diagnosis, owner, action = (
                "invalid_immutable_bank_or_binding",
                "person:owner",
                "prepare_population_bound_disposition",
            )
        elif aveli_invalid and not teacher_invalid:
            diagnosis, owner, action = (
                "invalid_unpublished_aveli_bank",
                "aveli_content_owner",
                "correct_via_aveli_authoring_and_review",
            )
        elif violations:
            diagnosis, owner, action = "invalid_unpublished_bank", "teacher", "correct_via_authoring_and_repeat_review"
        else:
            diagnosis, owner, action = (
                "no_structural_defect_observed",
                "backend_maintainer",
                "investigate_runtime_then_recheck_same_attempt",
            )
        after = _state(conn, version, attempt_id)
        before_hash, after_hash = _digest(before), _digest(after)
        if before_hash != after_hash:
            raise IntegrityTriageRefused("snapshot_changed")
        schema_hash = _schema_fingerprint(conn)
        bundle = get_bundle(ASSESSMENT_LEARNER_BUNDLE_ID, DEFAULT_LOCALE)
        prior_comparison = (
            "not_supplied"
            if expected_state_sha256 is None
            else "match"
            if expected_state_sha256 == before_hash
            else "mismatch"
        )
        return {
            "routine": ROUTINE,
            "correlation_id": correlation,
            "operator_user_id": actor,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "runtime": _runtime_identity(),
            "schema_runtime_sha256": schema_hash,
            "assessment_protocol": protocol,
            "text": {key: bundle[key] for key in ("bundle_id", "locale", "version", "hash")},
            "assessment_id": assessment,
            "version_id": version,
            "attempt_id": attempt_id,
            "aveli_version": selected_aveli_version,
            "scope": bank["scope"],
            "attempt_state": state,
            "placement_status": bank["placement_status"],
            "retirement_id": str(before["retirement"][0]["id"]) if before["retirement"] else None,
            "credential_present": bool(before["credential"]),
            "violation_classes": sorted(violations),
            "limitations": sorted(incomplete),
            "teacher_bank_hash": bank_hash_status,
            "aveli_seal": seal_status,
            "bank_snapshot_sha256": _digest(
                {"questions": questions, "keys": keys, "aveli": aveli_bank, "aveli_keys": aveli_keys, "seal": seal}
            ),
            "before_state_sha256": before_hash,
            "after_state_sha256": after_hash,
            "preincident_state_comparison": prior_comparison,
            "failed_request_nonmutation_proven": False,
            "diagnosis": diagnosis,
            "next_owner": owner,
            "next_action": action,
            "status": "unresolved",
            "escalation_owner": "person:owner",
            "transaction": {"isolation": "repeatable read", "read_only": True},
        }
