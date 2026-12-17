
from __future__ import annotations

from typing import Any

from ..repositories import diploma_requirements as repo
from . import diploma_requirements as requirements
from .assessment_presentation_service import render_text

LEARNER_SOURCE = "learner_request"
ERROR_CODE = "qualification_evidence_unavailable"


class QualificationRecoveryError(RuntimeError):
    def __init__(self, code: str, status_code: int) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


def _text(key: str) -> str:
    return render_text("assessment.learner.diploma.recovery." + key)


def _required(family_id: str, attempt_id: str) -> dict[str, Any]:
    return {
        "state": "required", "recovery_ref": None,
        "presentation": {"body": _text("required")},
        "action": {"kind": "request_recovery", "target": {"course_family_id": family_id, "attempt_id": attempt_id},
                   "presentation": {"label": _text("request")}},
    }


def _recorded(attempt_id: str, repair_id: str) -> dict[str, Any]:
    return {
        "state": "recorded", "recovery_ref": repair_id,
        "presentation": {"body": _text("recorded")},
        "action": {"kind": "view_recovery", "target": {"attempt_id": attempt_id, "recovery_ref": repair_id},
                   "presentation": {"label": _text("view")}},
    }


async def _open_case(conn: Any, *, round_id: str | None, attempt_id: str) -> dict | None:
    """The open case on either anchor: its newest ``blocked`` row without a ``restored`` successor."""
    return await repo.one(
        conn,
        """select b.id, b.outcome, b.opened_at from app.dpp_evidence_repairs b
           where (b.round_id=%s::uuid or b.attempt_id=%s::uuid) and b.outcome='blocked'
             and not exists (select 1 from app.dpp_evidence_repairs r where r.outcome='restored' and r.prior_state_ref=b.id)
           order by b.opened_at desc, b.id desc limit 1""",
        (round_id, attempt_id),
    )


async def _last_restored(conn: Any, *, round_id: str | None, attempt_id: str) -> dict | None:
    """The newest closed case on either anchor: a registered case is re-read after its restoration (S05a)."""
    return await repo.one(
        conn,
        """select id, outcome, opened_at from app.dpp_evidence_repairs
           where (round_id=%s::uuid or attempt_id=%s::uuid) and outcome='restored'
           order by opened_at desc, id desc limit 1""",
        (round_id, attempt_id),
    )


async def _chain_error(conn: Any, *, subject_id: str, family_id: str, round_id: str) -> bool:
    try:
        await requirements.resolve_round(conn, subject_id=subject_id, family_id=family_id, round_ref=round_id)
    except requirements.DiplomaRequirementsError as exc:
        if exc.code == ERROR_CODE:
            return True
        raise
    return False


async def _legacy_unprovable(conn: Any, *, subject_id: str, family_id: str, attempt_id: str) -> bool:
    try:
        legacy = await requirements.legacy_credential(conn, subject_id=subject_id, family_id=family_id, attempt_id=attempt_id)
    except requirements.DiplomaRequirementsError as exc:
        if exc.code == ERROR_CODE:
            return True
        raise
    return legacy is None


async def _target(conn: Any, *, subject_id: str, attempt: dict, family_id: str) -> tuple[dict | None, dict | None]:
    if attempt.get("submitted_at") is None:
        raise QualificationRecoveryError("attempt_not_submitted", 409)
    round_row = await repo.round_for_attempt(conn, subject_id=subject_id, family_id=family_id, attempt_id=str(attempt["id"]))
    chain = await repo.round_chain(conn, str(round_row["id"])) if round_row else None
    if chain and chain["pin"] and str(attempt["id"]) not in (str(chain["pin"]["passed_attempt_id"]), str(round_row["first_attempt_id"])):
        # Only the committed original pass carries the recovery surface (S05a); the round's first
        # attempt is accepted too because C2's resolver names it in its own request_recovery action.
        raise QualificationRecoveryError("qualification_recovery_not_applicable", 409)
    return round_row, chain


async def _state(conn: Any, *, subject_id: str, attempt: dict, family_id: str, round_row: dict | None, chain: dict | None) -> tuple[str, dict | None]:
    """``recorded`` with the case to re-read, ``required`` without one, or ``none``.

    A case lives on the round (chain rows) or on the preserved attempt (slot 0191: no
    round, or a round whose pin is missing); both anchors are read together so a case
    is never orphaned when the source act later restores the pin.
    """
    attempt_id = str(attempt["id"])
    round_id = str(round_row["id"]) if round_row is not None else None
    open_case = await _open_case(conn, round_id=round_id, attempt_id=attempt_id)
    if open_case is not None:
        return "recorded", open_case
    if round_row is not None:
        if chain and chain["pin"]:
            if await _chain_error(conn, subject_id=subject_id, family_id=family_id, round_id=round_id):
                return "required", None
            restored = await _last_restored(conn, round_id=round_id, attempt_id=attempt_id)
            return ("recorded", restored) if restored is not None else ("none", None)
        return ("required", None) if attempt.get("passed") is True else ("none", None)
    if attempt.get("passed") is not True:
        return "none", None
    # X14: a committed pass with no C2 round; the case is anchored on the preserved attempt.
    if await _legacy_unprovable(conn, subject_id=subject_id, family_id=family_id, attempt_id=attempt_id):
        return "required", None
    restored = await _last_restored(conn, round_id=None, attempt_id=attempt_id)
    return ("recorded", restored) if restored is not None else ("none", None)


async def read(conn: Any, *, subject_id: str, attempt: dict, family_id: str) -> dict[str, Any]:
    round_row, chain = await _target(conn, subject_id=subject_id, attempt=attempt, family_id=family_id)
    state, case = await _state(conn, subject_id=subject_id, attempt=attempt, family_id=family_id, round_row=round_row, chain=chain)
    if state == "recorded":
        return _recorded(str(attempt["id"]), str(case["id"]))
    if state == "required":
        return _required(family_id, str(attempt["id"]))
    raise QualificationRecoveryError("qualification_recovery_not_applicable", 409)


async def request(conn: Any, *, subject_id: str, attempt: dict, family_id: str, command_id: str) -> dict[str, Any]:
    """Open or re-read the learner's durable case; the same command replays, a foreign one conflicts."""
    await repo.lock(conn, [subject_id], [family_id])
    source_ref = LEARNER_SOURCE + ":" + str(attempt["id"]) + ":" + command_id
    bound = await repo.one(
        conn,
        """select id, round_id, attempt_id, source_evidence_ref from app.dpp_evidence_repairs
           where subject_id=%s and source_evidence_ref like %s order by opened_at, id limit 1""",
        (subject_id, LEARNER_SOURCE + ":%:" + command_id),
    )
    if bound is not None and str(bound["source_evidence_ref"]) != source_ref:
        # The command is bound to this subject and one original attempt (S05a).
        raise QualificationRecoveryError("command_conflict", 409)
    round_row, chain = await _target(conn, subject_id=subject_id, attempt=attempt, family_id=family_id)
    if bound is not None:
        # Retry re-reads the same case: open, or closed by its restoration; never a second row.
        round_id = str(round_row["id"]) if round_row is not None else None
        case = (await _open_case(conn, round_id=round_id, attempt_id=str(attempt["id"]))
                or await _last_restored(conn, round_id=round_id, attempt_id=str(attempt["id"])) or bound)
        return _recorded(str(attempt["id"]), str(case["id"]))
    state, case = await _state(conn, subject_id=subject_id, attempt=attempt, family_id=family_id, round_row=round_row, chain=chain)
    if state == "recorded":
        return _recorded(str(attempt["id"]), str(case["id"]))
    if state != "required":
        raise QualificationRecoveryError("qualification_recovery_not_applicable", 409)
    if round_row is not None and chain is not None and chain["pin"] is not None:
        pin, binding = chain["pin"], chain["pass_binding"]
        row = await repo.insert_evidence_repair(
            conn,
            subject_id=subject_id, family_id=family_id, round_id=str(round_row["id"]), pin_id=str(pin["id"]),
            pass_binding_id=str(binding["id"]) if binding else None, receipt_id=None,
            error_code=ERROR_CODE,
            source_evidence_ref=source_ref,
            prior_state_ref=str(binding["id"]) if binding else str(pin["id"]),
        )
        return _recorded(str(attempt["id"]), str(row["id"]))
    # No C2 round (C1-X14), or a round whose pin is missing: the case is anchored on the preserved attempt (slot 0191).
    row = await repo.insert_evidence_repair(
        conn,
        subject_id=subject_id, family_id=family_id, round_id=None, pin_id=None, attempt_id=str(attempt["id"]),
        pass_binding_id=None, receipt_id=None, error_code=ERROR_CODE, source_evidence_ref=source_ref,
        prior_state_ref=str(attempt["id"]),
    )
    return _recorded(str(attempt["id"]), str(row["id"]))
