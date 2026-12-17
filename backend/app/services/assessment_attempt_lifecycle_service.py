from __future__ import annotations

import hashlib
import json
from uuid import UUID

from psycopg.errors import CheckViolation, UniqueViolation
from psycopg.pq import TransactionStatus

from ..db import pool
from ..repositories import assessment_attempts as repo, assessments as assessments
from ..repositories import diploma_requirements as dpp_repo
from . import credential_conduct_service as conduct
from . import diploma_requirements as dpp, diploma_assessment_bridge as dpp_bridge


def _service():
    from . import assessment_attempt_service
    return assessment_attempt_service


def _command_id(value):
    try:
        if not isinstance(value, (str, UUID)):
            raise ValueError()
        return str(UUID(str(value)))
    except ValueError:
        raise _service().AssessmentAttemptRefusedError("client_refresh_required") from None


def request_hash(*, action, target, body):
    payload = {"action": action, "target": str(UUID(str(target))), "body": body}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


async def _run(conn, execute):
    # This savepoint also covers a cross-family command PK race: a losing
    # transaction cannot commit an orphan draw, acceptance or closure.
    if conn is not None:
        if conn.info.transaction_status == TransactionStatus.IDLE:
            await conn.execute("select 1")
        async with conn.transaction():
            return await execute(conn)
    async with pool.connection() as active:
        async with active.transaction():
            return await execute(active)


async def lock_family(*, user_id, assessment, conn):
    family = str(assessment["course_family_id"])
    if not await assessments.reserve_diploma_requirement_context(
        course_family_id=family, subject_ids=[user_id], conn=conn,
    ):
        raise _service().AssessmentAttemptRefusedError("client_refresh_required")
    # Issuance captures the family name after its timestamp is chosen. Reserve
    # that name before any family/attempt locks, including in the passive phase
    # where ordinary SQL writers do not join the assessment protocol.
    await assessments.reserve_assessment_references(
        course_family_id=family, subject_ids=[user_id], conn=conn, core_for_share=True,
    )
    async with conn.cursor() as cur:
        await cur.execute("select deletion_state from app.auth_subjects where user_id=%s::uuid", (user_id,))
        subject = await cur.fetchone()
        if not subject or subject[0] != "active":
            raise repo.AttemptNotFoundError()
        await cur.execute("select set_config('app.assessment_protocol','1',true)")
    await assessments.lock_assessment_family(course_family_id=family, conn=conn)
    locked = await assessments.lock_assessment_candidate(assessment_id=str(assessment["id"]), conn=conn)
    if str(locked["course_family_id"]) != family:
        raise _service()._integrity_refusal(operation="start", assessment=locked, violation_class="attempt_binding")
    return locked


async def _context(*, user_id, attempt_id, conn, lock=False):
    attempt = await repo.get_attempt(attempt_id=attempt_id, conn=conn)
    if not attempt or str(attempt["user_id"]) != str(user_id):
        raise repo.AttemptNotFoundError()
    version = await assessments.get_version(version_id=str(attempt["version_id"]), conn=conn)
    assessment = (
        await assessments.get_assessment(assessment_id=str(version["assessment_id"]), conn=conn) if version else None
    )
    if not assessment:
        raise _service()._integrity_refusal(operation="result", attempt=attempt, violation_class="attempt_binding")
    if str(assessment["scope"]) != "family":
        raise _service().AssessmentAttemptRefusedError("attempt_scope_invalid")
    if lock:
        assessment = await lock_family(user_id=user_id, assessment=assessment, conn=conn)
        attempt = await repo.lock_attempt(attempt_id=attempt_id, conn=conn)
        version = await assessments.get_version(version_id=str(attempt["version_id"]), conn=conn)
    return attempt, assessment, version


def _state_binding_is_valid(*, attempt, assessment, version, state, acceptance, closure):
    is_open = attempt["submitted_at"] is None and closure is None
    if (not state or str(state["user_id"]) != str(attempt["user_id"])
            or str(state["course_family_id"]) != str(assessment["course_family_id"])
            or state["is_open"] is not is_open or not conduct.acceptance_is_verified(acceptance)
            or acceptance["accepted_at"] != attempt["conduct_accepted_at"]):
        return False
    if is_open and version.get("retired_at") is not None:
        # Retirement's writer owns the closure. A GET must never repair it.
        return False
    return True


def binding_is_valid(*, attempt, assessment, version, state, acceptance, closure, command=None):
    if not _state_binding_is_valid(attempt=attempt, assessment=assessment, version=version,
                                   state=state, acceptance=acceptance, closure=closure):
        return False
    if state["registration_kind"] == "new":
        if (not command or str(command["attempt_id"]) != str(attempt["id"])
                or command["action"] != "start" or command["resolution"] != "started"
                or command["original_http_status"] != 201):
            return False
    return True


async def require_binding(*, attempt, assessment, version, conn, operation):
    state = await repo.get_state(attempt_id=str(attempt["id"]), conn=conn)
    acceptance = await repo.get_acceptance(attempt_id=str(attempt["id"]), conn=conn)
    closure = await repo.get_closure(attempt_id=str(attempt["id"]), conn=conn)
    # Preserve the original refusal order. Corrupt state/conduct cannot turn
    # an invalid registration_ref into a database cast error before refusal.
    if not _state_binding_is_valid(attempt=attempt, assessment=assessment, version=version,
                                   state=state, acceptance=acceptance, closure=closure):
        raise _service()._integrity_refusal(
            operation=operation,
            attempt=attempt,
            assessment=assessment,
            version=version,
            violation_class="attempt_binding",
        )
    command = None
    if state and state["registration_kind"] == "new":
        command = await repo.get_command(
            user_id=str(attempt["user_id"]), command_id=state["registration_ref"], conn=conn
        )
    if not binding_is_valid(
        attempt=attempt,
        assessment=assessment,
        version=version,
        state=state,
        acceptance=acceptance,
        closure=closure,
        command=command,
    ):
        raise _service()._integrity_refusal(
            operation=operation,
            attempt=attempt,
            assessment=assessment,
            version=version,
            violation_class="attempt_binding",
        )
    return state, closure


async def next_action(*, user_id, course_family_id, conn):
    service = _service()
    terminal_at = await repo.latest_family_terminal_at(user_id=user_id, course_family_id=course_family_id, conn=conn)
    deadline = terminal_at + service.DIPLOMA_COOLDOWN if terminal_at else None
    now = await service._db_now(conn)
    if deadline and deadline > now:
        return "wait", deadline, None
    projection = await service.gate.project_diploma_gate(user_id=user_id, course_family_id=course_family_id, conn=conn)
    projection = projection or {}
    ready = (projection.get("state") == service.gate.GATE_READY
             and projection.get("issuance_readiness", {}).get("state") == "ready")
    if ready:
        from . import courses_service
        ready = False
        for course in await assessments.list_family_premium_courses(course_family_id=course_family_id, conn=conn):
            access = await courses_service.read_canonical_course_access(user_id, str(course["id"]), conn=conn)
            if access.get("can_access"):
                ready = True
                break
    current = projection.get("version") or {}
    unavailable = (not current.get("published_at") or current.get("retired_at") is not None
                   or (projection.get("assessment") or {}).get("status") == "retired")
    reason = (None if ready or projection.get("state") == service.gate.GATE_PASSED
              else "unavailable" if unavailable else "blocked")
    return ("start" if ready else "back"), None, reason


async def project(*, attempt, assessment, version, conn, operation="result"):
    service = _service()
    if attempt["submitted_at"] is None and await repo.get_closure(attempt_id=str(attempt["id"]), conn=conn) is None:
        await dpp_bridge.round_for_attempt(conn, attempt=attempt, family_id=str(assessment["course_family_id"]), required=True)
    data = {"attempt": {
        "id": str(attempt["id"]), "assessment_id": str(assessment["id"]),
        "version_id": str(version["id"]), "scope": "family",
        "course_family_id": str(assessment["course_family_id"]), "version": int(version["version"]),
        "title": assessment["title"], "started_at": attempt["started_at"],
        "question_count": int(attempt["question_count"]), "conduct_accepted_at": attempt["conduct_accepted_at"],
    }}
    if attempt["submitted_at"] is not None:
        data.update(
            await service.read_result(user_id=str(attempt["user_id"]), attempt_id=str(attempt["id"]), conn=conn)
        )
        data["state"] = "submitted"
    else:
        _, closure = await require_binding(
            attempt=attempt, assessment=assessment, version=version, conn=conn, operation=operation
        )
        if closure is None:
            ids = service._ids(attempt["served_question_ids"])
            _, questions = await service._keys_for(
                served_ids=ids, assessment=assessment, version=version, attempt=attempt, operation=operation, conn=conn
            )
            data.update(
                state="open",
                next_action="resume",
                resume_attempt_id=str(attempt["id"]),
                questions=[
                    service._served_shape(
                        questions[qid],
                        n=n,
                        authority="teacher" if str(questions[qid].get("version_id")) == str(version["id"]) else "aveli",
                    )
                    for n, qid in enumerate(ids, 1)
                ],
            )
            return data
        data["state"] = {
            "voluntary_cancel": "aborted",
            "legacy_parallel": "closed_legacy",
            "version_retired": "closed_retired",
        }[closure["reason"]]
        data["closure"] = {
            key: (str(closure[key]) if key.endswith("_id") and closure[key] is not None else closure[key])
            for key in ("reason", "closed_at", "retained_attempt_id", "retirement_version_id", "transition_ref")
        }
        retained_id = closure.get("retained_attempt_id")
        if retained_id:
            retained, ra, rv = await _context(user_id=str(attempt["user_id"]), attempt_id=str(retained_id), conn=conn)
            if str(ra["course_family_id"]) != str(assessment["course_family_id"]):
                raise service._integrity_refusal(
                    operation=operation, attempt=attempt, violation_class="attempt_binding"
                )
            rc = await repo.get_closure(attempt_id=str(retained_id), conn=conn)
            rs = (
                "submitted"
                if retained["submitted_at"]
                else (
                    {
                        "voluntary_cancel": "aborted",
                        "legacy_parallel": "closed_legacy",
                        "version_retired": "closed_retired",
                    }[rc["reason"]]
                    if rc
                    else "open"
                )
            )
            data["closure"]["retained_attempt"] = {
                "id": str(retained_id),
                "version": int(rv["version"]),
                "started_at": retained["started_at"],
                "state": rs,
            }
    data["next_action"], deadline, data["next_action_reason"] = await next_action(
        user_id=str(attempt["user_id"]), course_family_id=str(assessment["course_family_id"]), conn=conn
    )
    data.pop("next_attempt_at", None)
    if deadline:
        data["next_attempt_at"] = deadline
    opened = await repo.open_family_attempt(
        user_id=str(attempt["user_id"]), course_family_id=str(assessment["course_family_id"]), conn=conn
    )
    if opened:
        data.update(next_action="resume", resume_attempt_id=str(opened["id"]))
    return data


def _with_command(payload, command, *, replayed):
    return {
        **payload,
        "command": {
            "id": str(command["command_id"]),
            "action": command["action"],
            "resolution": command["resolution"],
            "original_http_status": command["original_http_status"],
            "replayed": replayed,
        },
    }


async def _replay(*, user_id, command, digest, conn):
    if command["request_hash"] != digest:
        raise _service().AssessmentAttemptRefusedError("command_conflict")
    attempt, assessment, version = await _context(user_id=user_id, attempt_id=str(command["attempt_id"]), conn=conn)
    return _with_command(
        await project(attempt=attempt, assessment=assessment, version=version, conn=conn), command, replayed=True
    )


async def start(*, user_id, assessment_id, command_id, conduct_accepted, conduct_text_version,
                conn=None, new_start_access=None, restart_target=None):
    command_id = _command_id(command_id)
    hash_body = {"conduct_accepted": conduct_accepted, "conduct_text_version": conduct_text_version}
    if restart_target is not None:
        hash_body["restart_target"] = {"revoked_credential_id": str(UUID(str(restart_target["revoked_credential_id"])))}
    digest = request_hash(
        action="start",
        target=assessment_id,
        body=hash_body,
    )
    service = _service()

    async def execute(active):
        assessment = await assessments.get_assessment(assessment_id=assessment_id, conn=active)
        if not assessment or str(assessment["scope"]) != "family":
            raise assessments.AssessmentNotFoundError()
        assessment = await lock_family(user_id=user_id, assessment=assessment, conn=active)
        prior = await repo.get_command(user_id=user_id, command_id=command_id, conn=active)
        if prior:
            return await _replay(user_id=user_id, command=prior, digest=digest, conn=active)
        family = str(assessment["course_family_id"])
        round_context = await dpp.preflight_round_target(active, user_id, family, restart_target)
        population = await repo.list_family_attempts(user_id=user_id, course_family_id=family, conn=active)
        for old in population:
            if old["submitted_at"] is None and await repo.get_state(attempt_id=str(old["id"]), conn=active) is None:
                raise service._integrity_refusal(
                    operation="start", attempt=old, assessment=assessment, violation_class="attempt_binding"
                )
        attempt = await repo.open_family_attempt(user_id=user_id, course_family_id=family, conn=active)
        if attempt:
            attempt, assessment, version = await _context(user_id=user_id, attempt_id=str(attempt["id"]), conn=active)
            await dpp_bridge.round_for_attempt(active, attempt=attempt, family_id=family, required=True)
            resolution, status = "resumed", 200
        else:
            if new_start_access is not None:
                await new_start_access(assessment=assessment, conn=active)
            await dpp.require_published_requirements(active, family)
            version = await service._current_version_or_refuse(assessment=assessment, conn=active)
            eligibility = await assessments.family_eligibility(course_family_id=family, conn=active)
            if not eligibility["eligible"]:
                raise service.AssessmentAttemptRefusedError(
                    service.REFUSAL_FAMILY_NOT_ELIGIBLE,
                    assessment_id=assessment_id,
                    step_count=len(eligibility["courses"]),
                )
            head = await assessments.latest_published_aveli_bank_version(conn=active)
            if head is not None and not head["seal_valid"]:
                raise service._integrity_refusal(
                    operation="start", assessment=assessment, version=version, violation_class="bank_hash"
                )
            await service._gate_or_refuse(user_id=user_id, assessment=assessment, conn=active, allow_prior_pass=round_context["allow_prior_pass"])
            terminal_at = await repo.latest_family_terminal_at(user_id=user_id, course_family_id=family, conn=active)
            now = await service._db_now(active)
            if terminal_at and terminal_at + service.DIPLOMA_COOLDOWN > now:
                raise service.AssessmentAttemptRefusedError(
                    service.REFUSAL_COOLDOWN_ACTIVE,
                    assessment_id=assessment_id,
                    next_attempt_at=terminal_at + service.DIPLOMA_COOLDOWN,
                )
            revision = conduct.approved_revision(conduct_text_version)
            if (conduct_text_version is not None
                    and conduct_text_version != conduct.current_approved_version()):
                raise service.AssessmentAttemptRefusedError("conduct_text_version_unknown")
            if (
                conduct_accepted is not True
                or revision is None
                or conduct_text_version != conduct.current_approved_version()
            ):
                raise service.AssessmentAttemptRefusedError(
                    service.REFUSAL_CONDUCT_NOT_ACCEPTED, assessment_id=assessment_id
                )
            ids, _ = await service._draw(assessment=assessment, version=version, conn=active)
            attempt = await repo.create_attempt(
                user_id=user_id,
                version_id=str(version["id"]),
                served_question_ids=ids,
                started_at=now,
                conduct_accepted_at=now,
                conn=active,
            )
            await repo.save_acceptance(attempt_id=str(attempt["id"]), **revision, accepted_at=now, conn=active)
            await repo.register_new(
                attempt_id=str(attempt["id"]),
                user_id=user_id,
                course_family_id=family,
                registration_ref=command_id,
                conn=active,
            )
            resolution, status = "started", 201
        command = await repo.record_command(
            user_id=user_id,
            command_id=command_id,
            action="start",
            request_hash=digest,
            attempt_id=str(attempt["id"]),
            resolution=resolution,
            original_http_status=status,
            conn=active,
        )
        if resolution == "started":
            await dpp.open_round_for_attempt(active, user_id, family, str(attempt["id"]), command_id, restart_target)
        payload = await project(attempt=attempt, assessment=assessment, version=version, conn=active, operation="start")
        return _with_command(payload, command, replayed=False)
    try:
        return await _run(conn, execute)
    except UniqueViolation as exc:
        if exc.diag.constraint_name != "assessment_attempt_commands_pkey":
            raise

        async def recover(active, collision=exc):
            command = await repo.get_command(user_id=user_id, command_id=command_id, conn=active)
            if not command:
                raise collision
            if command["request_hash"] != digest:
                raise service.AssessmentAttemptRefusedError("command_conflict")
            payload = await read_lifecycle(user_id=user_id, attempt_id=str(command["attempt_id"]), conn=active)
            return _with_command(payload, command, replayed=True)
        return await _run(conn, recover)


async def cancel(*, user_id, attempt_id, command_id, conn=None):
    command_id = _command_id(command_id)
    digest = request_hash(action="cancel", target=attempt_id, body={})

    async def execute(active):
        attempt, assessment, version = await _context(user_id=user_id, attempt_id=attempt_id, conn=active, lock=True)
        prior = await repo.get_command(user_id=user_id, command_id=command_id, conn=active)
        if prior:
            return await _replay(user_id=user_id, command=prior, digest=digest, conn=active)
        await require_binding(attempt=attempt, assessment=assessment, version=version, conn=active, operation="cancel")
        closure = await repo.get_closure(attempt_id=attempt_id, conn=active)
        resolution = "already_terminal"
        if attempt["submitted_at"] is None and closure is None:
            await repo.create_closure(
                attempt_id=attempt_id, reason="voluntary_cancel", actor_user_id=user_id, conn=active
            )
            resolution = "cancelled"
        command = await repo.record_command(
            user_id=user_id,
            command_id=command_id,
            action="cancel",
            request_hash=digest,
            attempt_id=attempt_id,
            resolution=resolution,
            original_http_status=200,
            conn=active,
        )
        return _with_command(
            await project(attempt=attempt, assessment=assessment, version=version, conn=active), command, replayed=False
        )

    try:
        return await _run(conn, execute)
    except UniqueViolation as exc:
        if exc.diag.constraint_name != "assessment_attempt_commands_pkey":
            raise

        async def recover(active, collision=exc):
            command = await repo.get_command(user_id=user_id, command_id=command_id, conn=active)
            if command is None:
                raise collision
            if command["request_hash"] != digest:
                raise _service().AssessmentAttemptRefusedError("command_conflict")
            payload = await read_lifecycle(user_id=user_id, attempt_id=str(command["attempt_id"]), conn=active)
            return _with_command(payload, command, replayed=True)
        return await _run(conn, recover)


async def _lock_family_read(*, course_family_id, conn, attempt=None, assessment=None):
    try:
        await assessments.lock_assessment_family_read(course_family_id=course_family_id, conn=conn)
    except CheckViolation as exc:
        if exc.diag.message_primary != "assessment_family_protocol_missing":
            raise
        raise _service()._integrity_refusal(
            operation="result", violation_class="attempt_binding", attempt=attempt, assessment=assessment,
        ) from None


async def read_lifecycle(*, user_id, attempt_id, conn=None):
    async def execute(active):
        # The existing short family lock keeps the multi-query projection on one
        # terminal state without reserving any domain evidence or command.
        attempt, assessment, version = await _context(user_id=user_id, attempt_id=attempt_id, conn=active)
        # A concurrent submit locks DPP sources before acquiring the ASMT
        # family advisory. Match that order even if this attempt closes while
        # the reader waits. Shared source locks allow simultaneous readers.
        await dpp_repo.lock_result_sources(active, user_id, str(assessment["course_family_id"]))
        await _lock_family_read(
            course_family_id=str(assessment["course_family_id"]), conn=active,
            attempt=attempt, assessment=assessment,
        )
        attempt, assessment, version = await _context(user_id=user_id, attempt_id=attempt_id, conn=active)
        result = await project(attempt=attempt, assessment=assessment, version=version, conn=active)
        await _service()._require_active_reader(user_id=user_id, conn=active)
        return result
    return await _run(conn, execute)


async def read_family_state(*, user_id, course_family_id, conn=None):
    async def execute(active):
        if await assessments.get_course_family(course_family_id=course_family_id, conn=active) is None:
            await _service()._require_active_reader(user_id=user_id, conn=active)
            return {
                "course_family_id": course_family_id,
                "assessment_id": None,
                "open_attempt": None,
                "closures": [],
                "has_history": False,
                "next_action": "back",
                "next_attempt_at": None,
                "next_action_reason": "unavailable",
            }
        await _lock_family_read(course_family_id=course_family_id, conn=active)
        rows = await repo.list_family_attempts(user_id=user_id, course_family_id=course_family_id, conn=active)
        result = {"course_family_id": course_family_id, "open_attempt": None, "closures": [], "has_history": bool(rows)}
        placement = await assessments.get_family_assessment(course_family_id=course_family_id, conn=active)
        result["assessment_id"] = str(placement["id"]) if placement else None
        for row in rows:
            if row["submitted_at"] is not None:
                continue
            attempt, assessment, version = await _context(user_id=user_id, attempt_id=str(row["id"]), conn=active)
            payload = await project(attempt=attempt, assessment=assessment, version=version, conn=active)
            if payload["state"] == "open":
                if result["open_attempt"] is not None:
                    raise _service()._integrity_refusal(
                        operation="result", attempt=attempt, violation_class="attempt_binding"
                    )
                result["open_attempt"] = payload
            else:
                result["closures"].append(payload)
        action, deadline, reason = await next_action(user_id=user_id, course_family_id=course_family_id, conn=active)
        result.update(next_action="resume" if result["open_attempt"] else action, next_attempt_at=deadline,
                      next_action_reason=None if result["open_attempt"] else reason)
        if result["open_attempt"]:
            result["resume_attempt_id"] = result["open_attempt"]["attempt"]["id"]
        await _service()._require_active_reader(user_id=user_id, conn=active)
        return result
    return await _run(conn, execute)
