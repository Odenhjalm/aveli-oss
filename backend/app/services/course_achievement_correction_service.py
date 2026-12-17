from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
import json
import re
from typing import Any
from uuid import UUID

from .. import db
from ..repositories import course_achievement_corrections as repository
from . import diploma_owner_authority


class CourseAchievementCorrectionError(RuntimeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _fail(reason: str) -> None:
    raise CourseAchievementCorrectionError(reason)


def _uuid(value: Any, *, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    if type(value) not in (str, UUID):
        _fail("correction_invalid_request")
    try:
        return str(UUID(value) if type(value) is str else value)
    except ValueError:
        _fail("correction_invalid_request")


def _event(value: Any) -> int | None:
    if value is not None and (type(value) is not int or value <= 0):
        _fail("correction_invalid_request")
    return value


@asynccontextmanager
async def _connection(conn):
    if conn is not None:
        if getattr(conn, "autocommit", None) is not False:
            _fail("correction_transaction_required")
        yield conn
    else:
        async with db.pool.connection() as active_conn:
            async with active_conn.transaction():
                yield active_conn


def _same(row: dict, values: dict) -> bool:
    return all((str(row[key]) if isinstance(row[key], UUID) else row[key]) == value
               for key, value in values.items())


def _check_head(achievement: dict, head: dict | None, expected: str | None) -> None:
    actual = str(head["id"]) if head else None
    current = (
        (head["replacement_achievement_id"] or head["target_achievement_id"])
        if head
        else achievement["root_achievement_id"]
    )
    if actual != expected or str(current) != str(achievement["id"]):
        _fail("correction_conflict")


async def _reserve(*, conn, achievement, actor_id):
    subjects = await repository.reserve_subjects(conn=conn, subject_ids=[actor_id, str(achievement["subject_user_id"])])
    actor = subjects.get(actor_id)
    if actor is None or actor["role"] != "admin" or actor["deletion_state"] != "active":
        _fail("access_denied")


async def approve_correction(*, actor_user_id: str, approval_id: str,
                             target_achievement_id: str,
                             expected_correction_event_id: str | None,
                             reviewed_evidence_sha256: str, decision_ref: str,
                             reason_code: str, outcome: str,
                             replacement_input_event_id: int | None = None,
                             conn: Any | None = None) -> dict:
    actor, approval, target = map(_uuid, (actor_user_id, approval_id, target_achievement_id))
    expected = _uuid(expected_correction_event_id, optional=True)
    replacement_event = _event(replacement_input_event_id)
    if (type(reviewed_evidence_sha256) is not str
            or re.fullmatch(r"[0-9a-f]{64}", reviewed_evidence_sha256) is None
            or type(decision_ref) is not str or not decision_ref.strip()
            or type(reason_code) is not str or re.fullmatch(r"[a-z][a-z0-9_]{0,79}", reason_code) is None
            or outcome not in ("invalidate", "replace")
            or (outcome == "replace") != (replacement_event is not None)):
        _fail("correction_invalid_request")
    async with _connection(conn) as active:
        achievement = await repository.target(conn=active, achievement_id=target)
        if achievement is None:
            _fail("correction_not_found")
        await _reserve(conn=active, achievement=achievement, actor_id=actor)
        verified = await diploma_owner_authority.require_diploma_owner_actor(actor, conn=active)
        binding = json.dumps(asdict(verified), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        await repository.reserve_command(conn=active, key=f"course-achievement-approval:{approval}")
        proof = None
        if replacement_event is not None:
            proof = await repository.replacement_proof(
                conn=active, achievement=achievement, input_event_id=replacement_event
            )
            if proof is None:
                _fail("correction_evidence_invalid")
        values = dict(id=approval, target_achievement_id=target,
                      root_achievement_id=str(achievement["root_achievement_id"]),
                      previous_correction_event_id=expected, approved_by=actor,
                      bound_person_subject_id=actor, person_binding_revision=binding,
                      decision_ref=decision_ref, reason_code=reason_code,
                      reviewed_evidence_sha256=reviewed_evidence_sha256, outcome=outcome,
                      replacement_evidence_sha256=proof["evidence_sha256"] if proof else None)
        existing = await repository.approval(conn=active, approval_id=approval)
        if existing is not None:
            if not _same(existing, values):
                _fail("correction_conflict")
            return existing
        head = await repository.reserve_chain(conn=active, achievement=achievement)
        _check_head(achievement, head, expected)
        if achievement["evidence_sha256"] != reviewed_evidence_sha256:
            _fail("correction_evidence_invalid")
        if proof is not None and await repository.qualification_invalidated(
            conn=active,
            subject_id=str(achievement["subject_user_id"]),
            qualification_sha256=proof["p"]["qualification_sha256"],
        ):
            _fail("correction_evidence_invalid")
        if proof is not None and await repository.qualification_registered_in_other_chain(
                conn=active, achievement=achievement, qualification_sha256=proof["p"]["qualification_sha256"]):
            _fail("correction_evidence_already_registered")
        return await repository.insert_approval(conn=active, values=values)


async def execute_correction(*, actor_user_id: str, command_id: str, approval_id: str,
                             expected_correction_event_id: str | None,
                             replacement_input_event_id: int | None = None,
                             conn: Any | None = None) -> dict:
    """Consume one exact approval; the same actor/command replays its outcome."""
    actor, command, approval = map(_uuid, (actor_user_id, command_id, approval_id))
    expected = _uuid(expected_correction_event_id, optional=True)
    replacement_event = _event(replacement_input_event_id)
    async with _connection(conn) as active:
        approved = await repository.approval(conn=active, approval_id=approval)
        if approved is None:
            _fail("correction_not_found")
        achievement = await repository.target(conn=active, achievement_id=str(approved["target_achievement_id"]))
        assert achievement is not None
        await _reserve(conn=active, achievement=achievement, actor_id=actor)
        await repository.reserve_command(conn=active, key=f"course-achievement-command:{actor}:{command}")
        existing = await repository.correction(conn=active, actor_id=actor, command_id=command)
        if existing is not None:
            if not _same(existing, dict(approval_id=approval, previous_correction_event_id=expected,
                                        replacement_input_event_id=replacement_event)):
                _fail("correction_conflict")
            return existing
        head = await repository.reserve_chain(conn=active, achievement=achievement)
        approved = await repository.approval(conn=active, approval_id=approval, lock=True)
        if await repository.correction(conn=active, approval_id=approval) is not None:
            _fail("correction_approval_consumed")
        _check_head(achievement, head, expected)
        if (
            str(approved["previous_correction_event_id"]) if approved["previous_correction_event_id"] else None
        ) != expected:
            _fail("correction_conflict")
        if (approved["outcome"] == "replace") != (replacement_event is not None):
            _fail("correction_conflict")
        replacement_id = None
        if replacement_event is not None:
            proof = await repository.replacement_proof(
                conn=active, achievement=achievement, input_event_id=replacement_event
            )
            if proof is None or proof["evidence_sha256"] != approved["replacement_evidence_sha256"]:
                _fail("correction_evidence_invalid")
            if await repository.qualification_invalidated(
                conn=active,
                subject_id=str(achievement["subject_user_id"]),
                qualification_sha256=proof["p"]["qualification_sha256"],
            ):
                _fail("correction_evidence_invalid")
            if await repository.qualification_registered_in_other_chain(
                    conn=active, achievement=achievement, qualification_sha256=proof["p"]["qualification_sha256"]):
                _fail("correction_evidence_already_registered")
            replacement_id = await repository.insert_replacement(
                conn=active, achievement=achievement, input_event_id=replacement_event, approval_id=approval
            )
        return await repository.insert_correction(
            conn=active, approved=approved, actor_id=actor, command_id=command, replacement_id=replacement_id
        )
