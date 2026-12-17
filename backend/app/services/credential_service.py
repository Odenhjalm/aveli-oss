
from __future__ import annotations

import logging
from typing import Any, Mapping

from ..repositories import assessments as assessments_repo
from ..repositories import courses as courses_repo
from ..repositories import credentials as credentials_repo
from . import credential_conduct_service

logger = logging.getLogger(__name__)

ISSUED_BY_AUTHORITY = "aveli"

EVENT_ISSUED = "issued"
EVENT_REVOKED = "revoked"

STATUS_ACTIVE = "active"
STATUS_REVOKED = "revoked"

REFUSAL_REASON_BLANK = "reason_blank"

PROVENANCE_NONE = "none"

# Verification never says these (Law 8, Law 13).
FORBIDDEN_VERIFICATION_KEYS = frozenset(
    {"holder_subject_active", "holder_shows_badges", "user_id", "deletion_state", "account_status"}
)


class CredentialRevocationRefusedError(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"credential revocation refused: {reason}")
        self.reason = reason


class CredentialResultUnavailableError(RuntimeError):
    """Original credential facts cannot safely be rendered; never infer replacements."""

    reason = "assessment_result_unavailable"

    def __init__(self) -> None:
        super().__init__(self.reason)


async def _enrollment_source_provenance(
    *, user_id: str, course_family_id: str, conn: Any
) -> str:
    """The holder's enrollment source per premium course of the family, in family order (Law 11)."""
    courses = await assessments_repo.list_family_premium_courses(
        course_family_id=course_family_id, conn=conn
    )
    course_ids = [str(c["id"]) for c in courses]
    if not course_ids:
        return PROVENANCE_NONE
    enrollments = await courses_repo.list_course_enrollments_for_courses(
        user_id, course_ids, conn=conn
    )
    parts: list[str] = []
    for course_id in course_ids:
        enrollment = enrollments.get(course_id) or {}
        source = str(enrollment.get("source") or PROVENANCE_NONE).strip() or PROVENANCE_NONE
        parts.append(f"{course_id}={source}")
    return ";".join(parts)


def credential_summary(credential: Mapping[str, Any], *, assessment_version: int | None = None) -> dict[str, Any]:
    """What the holder and the result payload carry: number, title, date, version, status; no provenance (Law 11)."""
    if (any(not str(credential.get(key) or "").strip() for key in (
            "id", "credential_number", "title", "examiner_signature_name", "issued_at"))
            or credential.get("issued_by_authority") != ISSUED_BY_AUTHORITY
            or credential.get("status") not in (STATUS_ACTIVE, STATUS_REVOKED)
            or (assessment_version is not None and (
                type(assessment_version) is not int or assessment_version <= 0))):
        raise CredentialResultUnavailableError()
    summary = {
        "credential_id": str(credential["id"]),
        "credential_number": credential["credential_number"],
        "title": credential["title"],
        "examiner_signature_name": credential["examiner_signature_name"],
        "issued_at": credential["issued_at"],
        "issued_by_authority": credential["issued_by_authority"],
        "status": str(credential["status"]),
    }
    if assessment_version is not None:
        summary["assessment_version"] = int(assessment_version)
    return summary


class IssuanceEvidenceBlockedError(RuntimeError):

    def __init__(self, error_code: str, *, source_evidence_ref: str, prior_state_ref: str) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.source_evidence_ref = source_evidence_ref
        self.prior_state_ref = prior_state_ref


def _chain_block_code(exc: Exception) -> str | None:
    """The blocked-evidence class for a substrate guard that can fire inside the issuer's savepoint.

    The deferred branch-threshold trigger fires at the outer commit and cannot be
    seen here; the issuer's own branch derivation guarantees it. Anything not
    listed is an unknown failure and propagates to M04's retry/escalation.
    """
    from psycopg import errors

    message = str(getattr(getattr(exc, "diag", None), "message_primary", "") or exc)
    constraint = str(getattr(getattr(exc, "diag", None), "constraint_name", "") or "")
    if isinstance(exc, errors.RaiseException):
        for code in ("dpp_issuance_binding_mismatch", "dpp_issued_branch_mismatch", "dpp_issued_evidence_already_frozen"):
            if code in message:
                return code
        if message.startswith("credential conduct binding"):
            return "conduct_binding_mismatch"
    if isinstance(exc, errors.CheckViolation) and constraint == "credentials_family_name_issuance_source_check":
        return "family_name_source_unavailable"
    return None


def log_issuance_blocked(error_code: str, repair_ref: str) -> None:
    logger.warning("CREDENTIAL_ISSUANCE_BLOCKED", extra={"credential": {
        "event_type": "issuance_blocked", "error_code": error_code, "repair_ref": repair_ref}})


def log_issuance_failed(error_class: str) -> None:
    """An unknown issuer failure: the receipt goes back to M04's retry with a closed class only."""
    logger.warning("CREDENTIAL_ISSUANCE_FAILED", extra={"credential": {
        "event_type": "issuance_failed", "error_class": error_class}})


def _satisfied_branches(
    version: Mapping[str, Any], rows: list[Mapping[str, Any]], counts: Mapping[str, int] | None = None
) -> list[str]:
    """Exactly the branches whose full predicate holds in this locked read (A06/E05).

    ``counts`` carries the teacher-set policy's own facts (the family teacher and an explicit
    approval); without it only the evidence rows speak.
    """
    from . import practice_policy

    return practice_policy.frozen_branches(version, counts if counts is not None else practice_policy.summarize(rows))


async def _proven_chain(conn: Any, booking: Mapping[str, Any]) -> dict[str, Any]:
    """The frozen pass chain for the booking's round, or a blocked-evidence error.

    Every fact comes from rows written by authorized writers in the accepted pass
    transaction (C2 pin, C1 pass binding, ASMT attempt and conduct acceptance);
    nothing is filled from today's definition, conduct text or requirement version.
    """
    from ..repositories import assessment_attempts as attempts_repo
    from ..repositories import diploma_requirements as dpp_repo

    round_id, pin_id = str(booking["round_id"]), str(booking["pin_id"])
    subject_id, family_id = str(booking["provider_subject_id"]), str(booking["family_id"])

    def blocked(code: str, source: str, prior: str) -> IssuanceEvidenceBlockedError:
        return IssuanceEvidenceBlockedError(code, source_evidence_ref=source, prior_state_ref=prior)

    round_row = await dpp_repo.one(conn, "select * from app.dpp_qualification_rounds where id=%s", (round_id,))
    chain = await dpp_repo.round_chain(conn, round_id)
    pin, version, binding = chain["pin"], chain["version"], chain["pass_binding"]
    if round_row is None or pin is None or str(pin["id"]) != pin_id or version is None:
        raise blocked("requirement_pin_missing", "dpp_qualification_rounds:" + round_id, round_id)
    if binding is None:
        raise blocked("pass_binding_missing", "dpp_requirement_pins:" + str(pin["id"]), str(pin["id"]))
    if (str(pin["subject_id"]), str(pin["family_id"]), str(round_row["subject_id"]), str(round_row["family_id"])) != (
        subject_id, family_id, subject_id, family_id
    ) or str(binding["attempt_id"]) != str(pin["passed_attempt_id"]):
        raise blocked("pass_chain_mismatch", "dpp_pass_bindings:" + str(binding["id"]), str(binding["id"]))
    attempt = await attempts_repo.get_attempt(attempt_id=str(binding["attempt_id"]), conn=conn)
    if (
        attempt is None
        or str(attempt["user_id"]) != subject_id
        or attempt.get("passed") is not True
        or attempt.get("submitted_at") is None
        or str(attempt["version_id"]) != str(binding["assessment_version_id"])
    ):
        raise blocked("pass_attempt_mismatch", "assessment_attempts:" + str(binding["attempt_id"]), str(binding["id"]))
    acceptance = await attempts_repo.get_acceptance(attempt_id=str(attempt["id"]), conn=conn)
    if (
        attempt.get("conduct_accepted_at") is None
        or not credential_conduct_service.acceptance_is_verified(acceptance)
        or acceptance["accepted_at"] != attempt["conduct_accepted_at"]
    ):
        raise blocked("conduct_acceptance_unavailable", "assessment_conduct_acceptances:" + str(attempt["id"]), str(binding["id"]))
    version_row = await assessments_repo.get_version(version_id=str(binding["assessment_version_id"]), conn=conn)
    if version_row is None:
        raise blocked("assessment_version_missing", "assessment_versions:" + str(binding["assessment_version_id"]), str(binding["id"]))
    if chain["credential"] is None:
        active = await credentials_repo.get_active_credential(
            user_id=subject_id, course_family_id=str(binding["definition_family_id"]), conn=conn)
        if active is not None:
            raise blocked("active_credential_exists", "credentials:" + str(active["id"]), str(binding["id"]))
        by_attempt = await credentials_repo.get_credential_by_attempt(attempt_id=str(attempt["id"]), conn=conn)
        if by_attempt is not None:
            raise blocked("attempt_already_issued", "credentials:" + str(by_attempt["id"]), str(binding["id"]))
    return {
        "round": round_row, "pin": pin, "version": version, "binding": binding,
        "attempt": attempt, "acceptance": acceptance, "assessment_version": version_row,
        "credential": chain["credential"],
    }


async def issue_on_last_qualification(conn: Any, booking: Mapping[str, Any], receipt_id: str) -> dict[str, Any]:
    from ..repositories import diploma_requirements as dpp_repo
    from ..repositories import practice_bookings as bookings_repo
    from psycopg import Error as DatabaseError

    round_id, pin_id = str(booking["round_id"]), str(booking["pin_id"])
    existing = await bookings_repo.issued_round(conn, round_id)
    if existing is not None:
        credential = await credentials_repo.get_credential(credential_id=str(existing["id"]), conn=conn)
        version_row = await assessments_repo.get_version(version_id=str(credential["assessment_version_id"]), conn=conn)
        return credential_summary(credential, assessment_version=(version_row or {}).get("version"))
    chain = await _proven_chain(conn, booking)
    binding, attempt, version = chain["binding"], chain["attempt"], chain["version"]
    rows = await dpp_repo.qualified_evidence_rows(conn, round_id=round_id, pin_id=pin_id)
    satisfied = _satisfied_branches(
        version, rows, await dpp_repo.practice_facts(conn, round_id=round_id, pin_id=pin_id))
    if not satisfied:
        # The caller derives fullness from the same locked read; a mismatch is a
        # programming error, never a reason to issue or to retry forever.
        raise RuntimeError("issuance_not_due")
    subject_id, family_id = str(attempt["user_id"]), str(binding["definition_family_id"])
    try:
        async with conn.transaction():
            # The transaction may have waited for another writer. Pin actual issuance,
            # not transaction start, and use the same instant for the number's UTC year.
            issued_at = (await (await conn.execute("select clock_timestamp()")).fetchone())[0]
            number = await credentials_repo.next_credential_number(conn=conn, issued_at=issued_at)
            try:
                credential = await credentials_repo.insert_credential(
                    user_id=subject_id,
                    course_family_id=family_id,
                    title=str(binding["title"]),
                    examiner_signature_name=str(binding["examiner_signature_name"]),
                    assessment_attempt_id=str(attempt["id"]),
                    assessment_version_id=str(binding["assessment_version_id"]),
                    conduct_accepted_at=attempt["conduct_accepted_at"],
                    enrollment_source_provenance=str(binding["enrollment_source_provenance"]),
                    credential_number=number,
                    issued_at=issued_at,
                    conn=conn,
                )
            except credentials_repo.CredentialAlreadyActiveError:
                raise IssuanceEvidenceBlockedError(
                    "active_credential_exists", source_evidence_ref="credentials:" + subject_id + ":" + family_id,
                    prior_state_ref=str(binding["id"])) from None
            except credentials_repo.CredentialAttemptAlreadyUsedError:
                raise IssuanceEvidenceBlockedError(
                    "attempt_already_issued", source_evidence_ref="credentials:attempt:" + str(attempt["id"]),
                    prior_state_ref=str(binding["id"])) from None
            await credentials_repo.bind_attempt_conduct(
                credential_id=str(credential["id"]), attempt_id=str(attempt["id"]), conn=conn)
            event = await credentials_repo.insert_event(
                credential_id=str(credential["id"]), event=EVENT_ISSUED, created_at=issued_at, conn=conn)
            await dpp_repo.insert_issuance_binding(
                conn, credential_id=str(credential["id"]), round_id=round_id,
                pass_binding_id=str(binding["id"]), issued_event_id=str(event["id"]))
            # A06: per branch and recipient the latest server-ordered positive,
            # applicable head after the negative barrier; rows arrive in server
            # order, so the last surviving row per key is that head.
            latest: dict[tuple[str, str], Mapping[str, Any]] = {}
            for row in rows:
                if row["branch"] in satisfied:
                    latest[(str(row["branch"]), str(row["recipient_subject_id"]))] = row
            for (branch, recipient), row in latest.items():
                await dpp_repo.insert_issuance_branch_evidence(
                    conn, credential_id=str(credential["id"]), branch=branch,
                    recipient_subject_id=recipient, evidence_id=str(row["id"]))
    except DatabaseError as exc:
        code = _chain_block_code(exc)
        if code is None:
            raise
        raise IssuanceEvidenceBlockedError(
            code, source_evidence_ref="dpp_pass_bindings:" + str(binding["id"]), prior_state_ref=str(binding["id"])
        ) from None
    logger.info(
        "CREDENTIAL_ISSUED",
        extra={
            "credential": {
                "event_type": "issued",
                "credential_id": str(credential["id"]),
                "credential_number": number,
                "course_family_id": family_id,
                "assessment_version": int(chain["assessment_version"].get("version") or 0),
                "qualification_policy_kind": str(version["policy_kind"]),
                "satisfied_branches": satisfied,
                "receipt_id": str(receipt_id),
            }
        },
    )
    return credential_summary(credential, assessment_version=chain["assessment_version"].get("version"))


async def qualification_evidence_repair(conn: Any, repair_id: str) -> dict[str, Any]:
    from ..repositories import diploma_requirements as dpp_repo

    blocked = await dpp_repo.evidence_repair(conn, repair_id)
    if blocked is None or str(blocked["outcome"]) != "blocked":
        raise ValueError("repair_not_blocked")
    restored = await dpp_repo.one(
        conn,
        "select * from app.dpp_evidence_repairs where outcome='restored' and prior_state_ref=%s",
        (str(blocked["id"]),),
    )
    if restored is not None:
        return {"outcome": "restored", "repair_ref": str(restored["id"]), "replayed": True}
    subject_id, family_id = str(blocked["subject_id"]), str(blocked["family_id"])
    await dpp_repo.lock(conn, [subject_id], [family_id])
    restored = await dpp_repo.one(
        conn,
        "select * from app.dpp_evidence_repairs where outcome='restored' and prior_state_ref=%s",
        (str(blocked["id"]),),
    )
    if restored is not None:
        return {"outcome": "restored", "repair_ref": str(restored["id"]), "replayed": True}
    if blocked["round_id"] is None:
        return await _restore_attempt_case(conn, blocked)
    await dpp_repo.execute(conn, "select 1 from app.dpp_qualification_rounds where id=%s for update", (str(blocked["round_id"]),))
    await dpp_repo.execute(conn, "select 1 from app.dpp_requirement_pins where id=%s for update", (str(blocked["pin_id"]),))
    booking = {
        "round_id": blocked["round_id"], "pin_id": blocked["pin_id"],
        "provider_subject_id": blocked["subject_id"], "family_id": blocked["family_id"],
    }
    try:
        chain = await _proven_chain(conn, booking)
    except IssuanceEvidenceBlockedError as exc:
        return {"outcome": "blocked", "repair_ref": str(blocked["id"]), "error_code": exc.error_code}
    existing = await dpp_repo.one(
        conn, "select credential_id from app.dpp_issuance_bindings where round_id=%s", (str(blocked["round_id"]),))
    if existing is not None:
        return {"outcome": "blocked", "repair_ref": str(blocked["id"]), "error_code": "round_already_issued"}
    # The learner's reads (C2's resolver) must prove the same chain, or the case stays open (C1-S05a).
    from . import diploma_requirements as requirements

    try:
        await requirements.resolve_round(conn, subject_id=subject_id, family_id=family_id, round_ref=str(blocked["round_id"]))
    except requirements.DiplomaRequirementsError as exc:
        return {"outcome": "blocked", "repair_ref": str(blocked["id"]), "error_code": str(exc.code)}
    row = await dpp_repo.insert_evidence_repair(
        conn, subject_id=subject_id, family_id=family_id, round_id=str(blocked["round_id"]), pin_id=str(blocked["pin_id"]),
        pass_binding_id=str(chain["binding"]["id"]), receipt_id=str(blocked["receipt_id"]) if blocked["receipt_id"] else None,
        error_code=str(blocked["error_code"]), source_evidence_ref=str(blocked["source_evidence_ref"]),
        prior_state_ref=str(blocked["id"]), restored_state_ref=str(chain["binding"]["id"]),
    )
    if blocked["receipt_id"] is not None:
        await dpp_repo.execute(
            conn,
            "insert into app.dpp_response_processing_events(receipt_id,event_kind,recovery_ref) values(%s,'recovery_recorded',%s)",
            (str(blocked["receipt_id"]), str(row["id"])),
        )
        await dpp_repo.execute(
            conn,
            """update app.dpp_continuations set state='ready',lease_token=null,lease_until=null,attempt_count=0,
               next_attempt_at=clock_timestamp() where operation='qualify' and receipt_id=%s""",
            (str(blocked["receipt_id"]),),
        )
    logger.info("CREDENTIAL_EVIDENCE_RESTORED", extra={"credential": {"event_type": "evidence_restored",
                "repair_ref": str(row["id"]), "error_code": str(blocked["error_code"])}})
    return {"outcome": "restored", "repair_ref": str(row["id"]), "replayed": False}


async def _restore_attempt_case(conn: Any, blocked: dict) -> dict[str, Any]:
    """Slot 0191: a case anchored on the preserved attempt (no round, or a round whose pin was missing).

    With no round it is restored only by the authentic, provable legacy credential; with a
    round it is restored only when C2's resolver and the issuer's own chain proof now hold
    (the source act restored the pin). Nothing is issued and no command is handed back.
    """
    from ..repositories import diploma_requirements as dpp_repo
    from . import diploma_requirements as requirements

    subject_id, family_id, attempt_id = str(blocked["subject_id"]), str(blocked["family_id"]), str(blocked["attempt_id"])

    def blocked_with(code: str) -> dict[str, Any]:
        return {"outcome": "blocked", "repair_ref": str(blocked["id"]), "error_code": code}

    round_row = await dpp_repo.round_for_attempt(conn, subject_id=subject_id, family_id=family_id, attempt_id=attempt_id)
    if round_row is None:
        try:
            legacy = await requirements.legacy_credential(conn, subject_id=subject_id, family_id=family_id, attempt_id=attempt_id)
        except requirements.DiplomaRequirementsError as exc:
            return blocked_with(str(exc.code))
        if legacy is None:
            return blocked_with("legacy_credential_missing")
        restored_ref = str(legacy["id"])
    else:
        round_id = str(round_row["id"])
        await dpp_repo.execute(conn, "select 1 from app.dpp_qualification_rounds where id=%s for update", (round_id,))
        chain = await dpp_repo.round_chain(conn, round_id)
        if chain["pin"] is None:
            return blocked_with("requirement_pin_missing")
        await dpp_repo.execute(conn, "select 1 from app.dpp_requirement_pins where id=%s for update", (str(chain["pin"]["id"]),))
        try:
            await requirements.resolve_round(conn, subject_id=subject_id, family_id=family_id, round_ref=round_id)
        except requirements.DiplomaRequirementsError as exc:
            return blocked_with(str(exc.code))
        booking = {"round_id": round_id, "pin_id": chain["pin"]["id"], "provider_subject_id": subject_id, "family_id": family_id}
        try:
            proven = await _proven_chain(conn, booking)
        except IssuanceEvidenceBlockedError as exc:
            return blocked_with(exc.error_code)
        if await dpp_repo.one(conn, "select 1 from app.dpp_issuance_bindings where round_id=%s", (round_id,)) is not None:
            return blocked_with("round_already_issued")
        restored_ref = str(proven["binding"]["id"])
    row = await dpp_repo.insert_evidence_repair(
        conn, subject_id=subject_id, family_id=family_id, round_id=None, pin_id=None, attempt_id=attempt_id,
        pass_binding_id=None, receipt_id=None, error_code=str(blocked["error_code"]),
        source_evidence_ref=str(blocked["source_evidence_ref"]), prior_state_ref=str(blocked["id"]),
        restored_state_ref=restored_ref,
    )
    logger.info("CREDENTIAL_EVIDENCE_RESTORED", extra={"credential": {"event_type": "evidence_restored",
                "repair_ref": str(row["id"]), "error_code": str(blocked["error_code"])}})
    return {"outcome": "restored", "repair_ref": str(row["id"]), "replayed": False}


async def verify(*, credential_number: str, conn: Any | None = None) -> dict[str, Any] | None:
    """The public answer for a number: ``None`` for an unknown number and nothing else (Law 8).

    The holder's name is present only while she shows her badges and her subject is
    active; the answer never distinguishes a hidden name from a deleted account.
    """
    number = str(credential_number or "").strip().upper()
    if not number:
        return None
    facts = await credentials_repo.get_verification_facts(credential_number=number, conn=conn)
    if facts is None:
        return None
    show_name = bool(facts.get("holder_shows_badges")) and bool(facts.get("holder_subject_active"))
    answer: dict[str, Any] = {
        "credential_number": facts["credential_number"],
        "title": facts["title"],
        "course_family_id": str(facts["course_family_id"]),
        "course_family_name": facts.get("course_family_name"),
        "issued_at": facts["issued_at"],
        "issued_by_authority": ISSUED_BY_AUTHORITY,
        "assessment_version": int(facts["assessment_version"]),
        "status": str(facts["status"]),
        "revoked_at": facts.get("revoked_at") if str(facts["status"]) == STATUS_REVOKED else None,
        "holder_name": (facts.get("holder_display_name") or None) if show_name else None,
    }
    forbidden = FORBIDDEN_VERIFICATION_KEYS & set(answer)
    if forbidden:
        raise RuntimeError("verification must never carry: " + ", ".join(sorted(forbidden)))
    return answer


async def revoke(
    *, credential_id: str, actor_user_id: str, reason: str, conn: Any | None = None
) -> dict[str, Any]:
    """The operator's audited act: status → revoked and the ``revoked`` event, together (Law 7).

    Not exposed by any route in this program.
    """
    normalized_reason = str(reason or "").strip()
    if not normalized_reason:
        raise CredentialRevocationRefusedError(REFUSAL_REASON_BLANK)

    async def _execute(active_conn: Any) -> dict[str, Any]:
        credential = await credentials_repo.revoke_credential(
            credential_id=credential_id, actor=actor_user_id, reason=normalized_reason, conn=active_conn
        )
        await credentials_repo.insert_event(
            credential_id=credential_id,
            event=EVENT_REVOKED,
            actor=actor_user_id,
            reason=normalized_reason,
            conn=active_conn,
        )
        logger.warning(
            "CREDENTIAL_REVOKED",
            extra={
                "credential": {
                    "event_type": "revoked",
                    "credential_id": credential_id,
                    "actor": actor_user_id,
                    "reason": normalized_reason,
                }
            },
        )
        return credential_summary(credential)

    if conn is not None:
        return await _execute(conn)
    from ..db import pool

    async with pool.connection() as active_conn:  # type: ignore
        async with active_conn.transaction():  # type: ignore[attr-defined]
            return await _execute(active_conn)
