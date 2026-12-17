from __future__ import annotations

from typing import Any
from uuid import UUID, uuid5

from psycopg.pq import TransactionStatus

from ..repositories import assessment_attempts as attempts
from ..repositories import assessments
from ..repositories import diploma_requirements as repo
from . import assessment_attempt_lifecycle_service as lifecycle
from . import assessment_attempt_service
from . import dipl_completion_inventory_service as inventory


class QualificationTransitionRefused(RuntimeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def refuse(reason):
    raise QualificationTransitionRefused(reason)


def canonical_ids(values):
    if not isinstance(values, list) or not values:
        refuse("qualification_transition_scope_invalid")
    try:
        parsed = [str(UUID(value)) for value in values]
    except (ValueError, TypeError, AttributeError):
        refuse("qualification_transition_scope_invalid")
    if parsed != values or len(set(parsed)) != len(parsed):
        refuse("qualification_transition_scope_invalid")
    return sorted(parsed)


async def _source(conn, attempt_id, *, must_be_open):
    attempt = await attempts.get_attempt(attempt_id=attempt_id, conn=conn)
    if attempt is None:
        refuse("qualification_transition_source_missing")
    if must_be_open and not await repo.one(conn, "select user_id from app.auth_subjects where user_id=%s and deletion_state='active' and tombstoned_at is null", (attempt["user_id"],)):
        refuse("qualification_transition_subject_inactive")
    version = await assessments.get_version(version_id=str(attempt["version_id"]), conn=conn)
    assessment = await assessments.get_assessment(assessment_id=str(version["assessment_id"]), conn=conn) if version else None
    if not assessment or str(assessment["scope"]) != "family" or not version.get("published_at"):
        refuse("qualification_transition_source_invalid")
    try:
        state, closure = await lifecycle.require_binding(
            attempt=attempt, assessment=assessment, version=version, conn=conn,
            operation="qualification_transition",
        )
        await assessment_attempt_service._keys_for(
            served_ids=[str(v) for v in attempt["served_question_ids"]],
            assessment=assessment, version=version, attempt=attempt,
            operation="qualification_transition", conn=conn,
        )
    except (assessment_attempt_service.AssessmentAttemptRefusedError, ValueError):
        refuse("qualification_transition_source_invalid")
    if must_be_open and (attempt["submitted_at"] is not None or closure is not None or not state["is_open"]
                         or attempt["answers"] != {} or attempt["correct_count"] is not None
                         or attempt["passed"] is not None or attempt["grading_source"] is not None):
        refuse("qualification_transition_attempt_not_open")
    acceptance = await attempts.get_acceptance(attempt_id=attempt_id, conn=conn)
    command = None
    if state["registration_kind"] == "new":
        command = await attempts.get_command(user_id=str(attempt["user_id"]), command_id=state["registration_ref"], conn=conn)
    elif state["registration_kind"] != "legacy" or not state["registration_ref"].strip():
        refuse("qualification_transition_source_invalid")
    # Only immutable accepted-start facts: a later submission/closure does not
    # invalidate the original adoption receipt or rewrite its source digest.
    original = {key: attempt[key] for key in (
        "id", "user_id", "version_id", "served_question_ids", "question_count",
        "started_at", "conduct_accepted_at",
    )}
    registration = {key: state[key] for key in ("attempt_id", "user_id", "course_family_id", "registration_kind", "registration_ref")}
    return {
        "attempt": attempt, "state": state, "acceptance": acceptance, "command": command,
        "family_id": str(assessment["course_family_id"]),
        "source_sha256": inventory._digest({"attempt": original, "registration": registration, "acceptance": acceptance, "command": command}),
    }


async def population(conn, family_ids):
    """Read the entire explicit family scope; never discard an invalid member."""
    families = canonical_ids(family_ids)
    found = await repo.many(conn, "select id from app.course_families where id=any(%s::uuid[]) order by id", (families,))
    if [str(row["id"]) for row in found] != families:
        refuse("qualification_transition_family_missing")
    rows = await repo.many(conn, """select a.id from app.assessment_attempts a
        join app.assessment_versions v on v.id=a.version_id
        join app.assessments t on t.id=v.assessment_id
        where t.scope='family' and t.course_family_id=any(%s::uuid[])
          and a.submitted_at is null
          and not exists(select 1 from app.assessment_attempt_closures c where c.attempt_id=a.id)
        order by a.id""", (families,))
    result = []
    for row in rows:
        source = await _source(conn, str(row["id"]), must_be_open=True)
        own = await repo.round_for_attempt(conn, subject_id=str(source["attempt"]["user_id"]),
                                          family_id=source["family_id"], attempt_id=str(row["id"]))
        result.append({"attempt_id": str(row["id"]), "subject_id": str(source["attempt"]["user_id"]),
                       "family_id": source["family_id"], "source_sha256": source["source_sha256"],
                       "existing_round_ref": str(own["id"]) if own else None})
    return result


def _command_id(transition_ref, attempt_id, binding):
    # A receipt belongs to the exact reviewed scope and immutable source set,
    # not merely an attempt UUID. Altering actor, families or evidence yields a
    # different command identity and can never claim an existing adopted round.
    return str(uuid5(UUID(transition_ref), "qualification_round_transition:" + binding + ":" + attempt_id))


async def _existing(conn, row, transition_ref, actor_id, binding, *, replay):
    source = await _source(conn, row["attempt_id"], must_be_open=not replay)
    if (source["source_sha256"] != row["source_sha256"] or source["family_id"] != row["family_id"]
            or str(source["attempt"]["user_id"]) != row["subject_id"]):
        refuse("qualification_transition_source_changed")
    own = await repo.round_for_attempt(conn, subject_id=row["subject_id"], family_id=row["family_id"], attempt_id=row["attempt_id"])
    command = await repo.command(conn, actor_id, _command_id(transition_ref, row["attempt_id"], binding))
    if command is not None:
        if (own is None or command["domain"] != "requirements" or command["operation"] != "qualification_round_transition"
                or str(command["family_id"]) != row["family_id"] or str(command["target_ref"]) != row["family_id"]
                or command["binding_kind"] != "immutable_revision" or str(command["bound_revision_ref"]) != str(own["id"])
                or str(command["result_ref"]) != str(own["id"]) or command["outcome_code"] != "adopted"
                or str(own["transition_ref"]) != transition_ref):
            refuse("qualification_transition_receipt_conflict")
        admission = (await repo.round_chain(conn, str(own["id"])))["admission"]
        expected_command = source["command"]["command_id"] if source["command"] else None
        if (not admission or admission["admission_kind"] != "adopted_accepted_start"
                or str(admission["attempt_id"]) != row["attempt_id"]
                or admission["accepted_start_at"] != source["attempt"]["started_at"]
                or admission["registration_ref"] != source["state"]["registration_ref"]
                or admission["source_start_command_id"] != expected_command):
            refuse("qualification_transition_receipt_conflict")
        return own, source
    if own is not None:
        # A completed transition cannot be claimed by another act/operator.
        # Normal post-C2 starts already have valid rounds and need no adoption.
        if (row.get("existing_round_ref") != str(own["id"])
                or str(own.get("transition_ref")) == transition_ref):
            refuse("qualification_transition_already_bound")
        await _valid_current_round(conn, row, own)
        return own, source
    if replay or await repo.current_round(conn, row["subject_id"], row["family_id"]):
        refuse("qualification_transition_round_conflict")
    return None, source


def _binding(family_ids, expected, actor_id):
    return inventory._digest({"family_ids": family_ids, "population": expected, "actor_id": actor_id})


async def _valid_current_round(conn, row, own):
    head = await repo.current_round(conn, row["subject_id"], row["family_id"])
    admission = (await repo.round_chain(conn, str(own["id"])))["admission"]
    first = await _source(conn, str(own["first_attempt_id"]), must_be_open=False)
    command = first["command"]["command_id"] if first["command"] else None
    if (head is None or head["id"] != own["id"] or not admission
            or str(admission["attempt_id"]) != str(own["first_attempt_id"])
            or str(admission["conduct_attempt_id"]) != str(own["first_attempt_id"])
            or admission["accepted_start_at"] != first["attempt"]["started_at"]
            or admission["source_start_command_id"] != command
            or (own["opening_kind"] != "adopted_accepted_start"
                and (admission["admission_kind"] != "captured_start_set" or command is None
                     or own["asmt_start_command_id"] != command))):
        refuse("qualification_transition_existing_round_invalid")
    if own["opening_kind"] == "adopted_accepted_start":
        receipt = await repo.one(conn, """select command_id from app.dpp_commands
            where domain='requirements' and operation='qualification_round_transition'
              and family_id=%s and target_ref=%s and binding_kind='immutable_revision'
              and bound_revision_ref=%s and result_ref=%s and outcome_code='adopted'""",
            (row["family_id"], row["family_id"], own["id"], own["id"]))
        if (admission["admission_kind"] != "adopted_accepted_start"
                or admission["registration_ref"] != first["state"]["registration_ref"]
                or own["asmt_start_command_id"] != command or receipt is None):
            refuse("qualification_transition_existing_round_invalid")


async def assert_scope_complete(conn, family_ids):
    """After any wait/replay, no live member may be silently omitted."""
    for row in await population(conn, family_ids):
        own = await repo.round_for_attempt(conn, subject_id=row["subject_id"], family_id=row["family_id"], attempt_id=row["attempt_id"])
        if own is None:
            refuse("qualification_transition_population_incomplete")
        await _valid_current_round(conn, row, own)


async def receipts(conn, *, family_ids, expected, transition_ref, actor_id):
    """Return only a complete durable adoption set, never a partial success."""
    rows = await repo.many(conn, "select first_attempt_id from app.dpp_qualification_rounds where transition_ref=%s order by first_attempt_id", (transition_ref,))
    if not rows:
        return None
    if not {str(row["first_attempt_id"]) for row in rows}.issubset({row["attempt_id"] for row in expected}):
        refuse("qualification_transition_receipt_scope_changed")
    results = []
    binding = _binding(family_ids, expected, actor_id)
    for row in expected:
        own, _ = await _existing(conn, row, transition_ref, actor_id, binding, replay=True)
        item = {"attempt_id": row["attempt_id"], "round_ref": str(own["id"])}
        if row.get("existing_round_ref") is not None:
            item["already_current"] = True
        results.append(item)
    await assert_scope_complete(conn, family_ids)
    return results


async def adopt(conn, *, family_ids, expected, transition_ref, actor_id, before_write=None):
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        refuse("qualification_transition_transaction_required")
    async with conn.transaction():
        return await _adopt(conn, family_ids=family_ids, expected=expected,
                            transition_ref=transition_ref, actor_id=actor_id, before_write=before_write)


async def _adopt(conn, *, family_ids, expected, transition_ref, actor_id, before_write):
    families = canonical_ids(family_ids)
    if str(UUID(transition_ref)) != transition_ref:
        refuse("qualification_transition_identity_invalid")
    await conn.execute("select id from app.assessment_attempt_protocol_control where id=1 for update")
    await conn.execute("select id from app.course_achievement_protocol_control where id=1 for update")
    if not await repo.one(conn, "select user_id from app.auth_subjects where user_id=%s and role='admin' and deletion_state='active' and tombstoned_at is null", (actor_id,)):
        refuse("qualification_transition_actor_invalid")
    replay = await receipts(conn, family_ids=families, expected=expected, transition_ref=transition_ref, actor_id=actor_id)
    if replay is not None:
        return {"status": "noop", "bindings": replay}
    if await population(conn, families) != expected:
        refuse("qualification_transition_population_changed")
    await repo.lock(conn, sorted({actor_id, *(row["subject_id"] for row in expected)}), families)
    prepared = []
    binding = _binding(families, expected, actor_id)
    for row in expected:
        own, source = await _existing(conn, row, transition_ref, actor_id, binding, replay=False)
        prepared.append((row, source, own))
    # The caller's transaction/savepoint rolls back all rows after a late fault.
    result = []
    for row, source, own in prepared:
        if own is not None:
            result.append({"attempt_id": row["attempt_id"], "round_ref": str(own["id"]), "already_current": True})
            continue
        if before_write:
            await before_write()
        original_command = source["command"]["command_id"] if source["command"] else None
        own = await repo.one(conn, """insert into app.dpp_qualification_rounds
            (subject_id,family_id,ordinal,opening_kind,first_attempt_id,asmt_start_command_id,transition_ref)
            values(%s,%s,1,'adopted_accepted_start',%s,%s,%s) returning *""",
            (row["subject_id"], row["family_id"], row["attempt_id"], original_command, transition_ref))
        await repo.execute(conn, """insert into app.dpp_subtest_admissions
            (round_id,admission_kind,attempt_id,conduct_attempt_id,accepted_start_at,registration_ref,source_start_command_id)
            values(%s,'adopted_accepted_start',%s,%s,%s,%s,%s)""",
            (own["id"], row["attempt_id"], row["attempt_id"], source["attempt"]["started_at"], source["state"]["registration_ref"], original_command))
        await repo.execute(conn, "insert into app.dpp_subject_round_heads(subject_id,family_id,round_id) values(%s,%s,%s)",
                           (row["subject_id"], row["family_id"], own["id"]))
        await repo.record_command(conn, actor_id=actor_id, command_id=_command_id(transition_ref, row["attempt_id"], binding),
                                  domain="requirements", operation="qualification_round_transition", family_id=row["family_id"],
                                  revision_ref=str(own["id"]), outcome="adopted", result_ref=str(own["id"]))
        result.append({"attempt_id": row["attempt_id"], "round_ref": str(own["id"])})
    # No open member may disappear or lack the proven relation at barrier release.
    def sources(rows):
        return [{key: value for key, value in row.items() if key != "existing_round_ref"} for row in rows]
    if sources(await population(conn, families)) != sources(expected):
        refuse("qualification_transition_population_changed")
    for row in expected:
        await _existing(conn, row, transition_ref, actor_id, binding, replay=True)
    await assert_scope_complete(conn, families)
    return {"status": "adopted" if any(not row.get("already_current") for row in result) else "unchanged", "bindings": result}
