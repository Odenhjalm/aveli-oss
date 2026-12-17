
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import hashlib
import json
import re
from typing import Any, Awaitable, Callable, Mapping
from uuid import UUID

from psycopg.rows import dict_row

from ..repositories import assessment_attempts as attempts_repo
from ..repositories import assessments as assessments_repo
from . import credential_conduct_service


class AssessmentAttemptTransitionRefusedError(RuntimeError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def _refuse(reason: str) -> None:
    raise AssessmentAttemptTransitionRefusedError(reason)


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return result if result.tzinfo is not None else None


def _check_conduct(attempt: Mapping[str, Any], evidence: Mapping[str, Any], *, historical: bool) -> None:
    text_version = evidence.get("text_version")
    if type(text_version) is not int:
        _refuse("conduct_evidence_invalid")
    approved = credential_conduct_service.approved_revision(text_version)
    if approved is None or any(evidence.get(key) != approved[key] for key in (
        "text_version", "bundle_id", "locale", "bundle_hash", "ratification_id",
    )):
        _refuse("conduct_evidence_unverified")
    accepted_at = _time(evidence.get("accepted_at"))
    if accepted_at is None or accepted_at != attempt.get("conduct_accepted_at"):
        _refuse("conduct_evidence_time_mismatch")
    if historical and (not isinstance(evidence.get("source_ref"), str) or not evidence["source_ref"].strip()):
        _refuse("conduct_historical_source_missing")


async def transition_legacy_attempts(
    *, expected_attempt_ids: list[str], conduct_evidence: Mapping[str, Mapping[str, Any]],
    transition_ref: str, transition_digest: str, conn: Any,
    before_first_write: Callable[[], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    if not isinstance(transition_ref, str) or not transition_ref.strip():
        _refuse("transition_reference_missing")
    if not isinstance(transition_digest, str) or re.fullmatch(r"[0-9a-f]{64}", transition_digest) is None:
        _refuse("transition_digest_invalid")
    try:
        expected = [str(UUID(value)) for value in expected_attempt_ids]
        supplied = {str(UUID(key)): value for key, value in conduct_evidence.items()}
    except (ValueError, TypeError, AttributeError):
        _refuse("transition_population_invalid")
    if len(set(expected)) != len(expected) or len(supplied) != len(conduct_evidence):
        _refuse("transition_population_invalid")

    # Acquiring the exclusive control first avoids a shared-to-exclusive upgrade
    # between two cutovers. Old statement writers cannot pass behind this lock.
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select * from app.assessment_attempt_protocol_control where id=1 for update")
        control = await cur.fetchone()
        if control is None or control["enforced_at"] is not None:
            _refuse("transition_requires_passive_protocol")
        await cur.execute("select app.assessment_lock_protocol()")
        await cur.execute("select set_config('app.assessment_protocol','1',true)")

    # This is a savepoint inside the caller's transaction, started above. A late
    # deferred/SQL error rolls back all transition facts without a partial cutover.
    async with conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""select x.*,a.id as assessment_id,a.course_family_id,
                    r.version_id as retired_version_id,s.registration_kind,s.is_open,
                    c.reason as closure_reason
                from app.assessment_attempts x
                join app.assessment_versions v on v.id=x.version_id
                join app.assessments a on a.id=v.assessment_id
                left join app.assessment_version_retirements r on r.version_id=v.id
                left join app.assessment_diploma_attempt_states s on s.attempt_id=x.id
                left join app.assessment_attempt_closures c on c.attempt_id=x.id
                where a.scope='family' and x.submitted_at is null
                order by x.started_at desc,x.id desc""")
            population = [dict(row) for row in await cur.fetchall()]
        if sorted(str(row["id"]) for row in population) != sorted(expected):
            _refuse("transition_population_changed")
        if not set(supplied).issubset(set(expected)):
            _refuse("conduct_evidence_outside_population")

        subjects = sorted({str(row["user_id"]) for row in population})
        families = sorted({str(row["course_family_id"]) for row in population})
        owners = sorted({str(row["assessment_id"]) for row in population})
        async with conn.cursor() as cur:
            await cur.execute(
                "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) order by user_id for key share",
                (subjects,),
            )
            await cur.fetchall()
            # All families are adopted only here, under the exclusive barrier;
            # active SQL requires guards for even families without attempts.
            await cur.execute("select id from app.course_families order by id for key share")
            all_families = [str(row[0]) for row in await cur.fetchall()]
        from ..repositories.courses import _acquire_course_family_locks

        await _acquire_course_family_locks(conn, all_families)
        for family_id in families:
            await assessments_repo.lock_assessment_family(course_family_id=family_id, conn=conn)
        for assessment_id in owners:
            await assessments_repo.lock_assessment_candidate(assessment_id=assessment_id, conn=conn)
        for attempt_id in sorted(expected):
            await attempts_repo.lock_attempt(attempt_id=attempt_id, conn=conn)

        from . import assessment_attempt_service

        missing_acceptances: dict[str, Mapping[str, Any]] = {}
        for attempt in population:
            attempt_id = str(attempt["id"])
            version = await assessments_repo.get_version(version_id=str(attempt["version_id"]), conn=conn)
            assessment = await assessments_repo.get_assessment(assessment_id=str(attempt["assessment_id"]), conn=conn)
            if (version is None or version.get("published_at") is None or assessment is None
                    or attempt["answers"] != {} or attempt["correct_count"] is not None
                    or attempt["passed"] is not None or attempt["grading_source"] is not None):
                _refuse("transition_attempt_invalid")
            # Original pinned evidence is verified without today's gate, source
            # membership or current version. Retirement is a closure reason.
            await assessment_attempt_service._keys_for(
                served_ids=[str(value) for value in attempt["served_question_ids"]],
                assessment=assessment, version=version, attempt=attempt,
                operation="legacy_transition", conn=conn,
            )
            existing = await attempts_repo.get_acceptance(attempt_id=attempt_id, conn=conn)
            if existing is not None:
                _check_conduct(attempt, existing, historical=existing["evidence_kind"] == "historical_verified")
                if attempt_id in supplied:
                    _check_conduct(attempt, supplied[attempt_id], historical=True)
            else:
                if attempt["registration_kind"] == "new":
                    _refuse("transition_new_acceptance_missing")
                evidence = supplied.get(attempt_id)
                if not isinstance(evidence, Mapping):
                    _refuse("conduct_historical_evidence_missing")
                _check_conduct(attempt, evidence, historical=True)
                missing_acceptances[attempt_id] = evidence
            state = await attempts_repo.get_state(attempt_id=attempt_id, conn=conn)
            if state is not None and (
                str(state["user_id"]) != str(attempt["user_id"])
                or str(state["course_family_id"]) != str(attempt["course_family_id"])
                or state["is_open"] != (attempt["closure_reason"] is None)
            ):
                _refuse("transition_state_invalid")
            if state is not None and state["registration_kind"] == "new":
                async with conn.cursor() as cur:
                    await cur.execute("select app.assessment_assert_attempt_binding(%s::uuid,true)", (attempt_id,))
                    await cur.execute(
                        """select 1 from app.assessment_attempt_commands
                        where user_id=%s::uuid and attempt_id=%s::uuid and command_id::text=%s
                          and action='start' and resolution='started' and original_http_status=201""",
                        (str(attempt["user_id"]), attempt_id, state["registration_ref"]),
                    )
                    if await cur.fetchone() is None:
                        _refuse("transition_new_command_invalid")

        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for attempt in population:
            groups[(str(attempt["user_id"]), str(attempt["course_family_id"]))].append(attempt)
        retained: list[str] = []
        closures: list[tuple[dict[str, Any], str, str | None]] = []
        for group in groups.values():
            open_valid = [row for row in group if row["closure_reason"] is None and row["retired_version_id"] is None]
            winner = str(open_valid[0]["id"]) if open_valid else None
            if winner is not None:
                retained.append(winner)
            for row in group:
                if row["closure_reason"] is not None:
                    continue
                if row["retired_version_id"] is not None:
                    closures.append((row, "version_retired", None))
                elif str(row["id"]) != winner:
                    if row["registration_kind"] == "new":
                        _refuse("transition_conflicts_with_new_attempt")
                    closures.append((row, "legacy_parallel", winner))

        # Every check above precedes the first product write. Closures precede
        # retained-open registration, preserving the partial unique index.
        if before_first_write is not None:
            await before_first_write()
        async with conn.cursor() as cur:
            await cur.execute("""insert into app.assessment_family_protocols(family_id)
                select id from app.course_families order by id on conflict(family_id) do nothing""")
        for attempt_id, evidence in missing_acceptances.items():
            await attempts_repo.save_acceptance(
                attempt_id=attempt_id, text_version=evidence["text_version"],
                bundle_id=evidence["bundle_id"], locale=evidence["locale"],
                bundle_hash=evidence["bundle_hash"], ratification_id=evidence["ratification_id"],
                accepted_at=evidence["accepted_at"], evidence_kind="historical_verified",
                source_ref=evidence["source_ref"], conn=conn,
            )
        for attempt, reason, winner in closures:
            await attempts_repo.create_closure(
                attempt_id=str(attempt["id"]), reason=reason,
                retirement_version_id=str(attempt["version_id"]) if reason == "version_retired" else None,
                transition_ref=transition_ref if reason == "legacy_parallel" else None,
                transition_digest=transition_digest if reason == "legacy_parallel" else None,
                retained_attempt_id=winner, conn=conn,
            )
        closing_ids = {str(row["id"]) for row, _, _ in closures}
        ordered = sorted(population, key=lambda row: str(row["id"]) in retained)
        async with conn.cursor() as cur:
            for attempt in ordered:
                if attempt["registration_kind"] is not None:
                    continue
                attempt_id = str(attempt["id"])
                await cur.execute(
                    """insert into app.assessment_diploma_attempt_states
                    (attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref)
                    values(%s::uuid,%s::uuid,%s::uuid,%s,'legacy',%s)""",
                    (
                        attempt_id,
                        str(attempt["user_id"]),
                        str(attempt["course_family_id"]),
                        attempt["closure_reason"] is None and attempt_id not in closing_ids,
                        transition_ref,
                    ),
                )
            # Check just our facts now. Do not change the caller's deferred mode.
            for attempt_id in sorted(expected):
                await cur.execute("select app.assessment_assert_attempt_binding(%s::uuid,false)", (attempt_id,))

        digest = hashlib.sha256(json.dumps(
            [{key: str(row[key]) for key in ("id", "user_id", "version_id", "started_at", "conduct_accepted_at")}
             for row in population], sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        return {"population_count": len(population), "population_digest": digest,
                "retained_attempt_ids": sorted(retained), "closed_attempt_ids": sorted(closing_ids),
                "transition_ref": transition_ref, "transition_digest": transition_digest}
