"""C2 integration through ASMT's existing transaction, without issuance or GET writes."""

from ..repositories import diploma_requirements as repo
from . import diploma_requirements as requirements
from . import assessment_presentation_service as presentation


async def round_for_attempt(conn, *, attempt, family_id, required=False):
    row = await repo.round_for_attempt(
        conn,
        subject_id=str(attempt["user_id"]),
        family_id=family_id,
        attempt_id=str(attempt["id"]),
    )
    if row is None and required:
        raise requirements.DiplomaRequirementsError(
            "qualification_round_transition_pending"
        )
    return row


async def passed_result(conn, *, attempt, family_id, credential):
    row = await round_for_attempt(conn, attempt=attempt, family_id=family_id)
    if row is None:
        if credential is None:
            raise requirements.DiplomaRequirementsError(
                "qualification_evidence_unavailable",
                recovery_family_id=family_id,
                recovery_attempt_id=str(attempt["id"]),
            )
        legacy = await requirements.legacy_credential(
            conn,
            subject_id=str(attempt["user_id"]),
            family_id=family_id,
            attempt_id=str(attempt["id"]),
            credential_id=credential["credential_id"],
        )
        if legacy is None:
            raise requirements.DiplomaRequirementsError(
                "qualification_evidence_unavailable",
                recovery_family_id=family_id,
                recovery_attempt_id=str(attempt["id"]),
            )
        chain = None
    else:
        chain = await repo.round_chain(conn, str(row["id"]))
        pin, binding = chain["pin"], chain["pass_binding"]
        if (
            not pin
            or not binding
            or str(pin["passed_attempt_id"]) != str(attempt["id"])
            or str(binding["attempt_id"]) != str(attempt["id"])
        ):
            raise requirements.DiplomaRequirementsError(
                "qualification_evidence_unavailable",
                recovery_family_id=family_id,
                recovery_attempt_id=str(attempt["id"]),
            )
        await requirements.resolve_round(
            conn,
            subject_id=str(attempt["user_id"]),
            family_id=family_id,
            round_ref=str(row["id"]),
            result_read=True,
        )
    version_ref = str(chain["version"]["id"]) if chain else None
    progress = {
        "state": "issued" if credential else "pending_practice",
        "qualification_round_ref": str(row["id"]) if row else None,
        "requirements_version_ref": version_ref,
    }
    actions = []
    if credential is None:
        actions.append(
            {
                "kind": "view_requirements",
                "target": {
                    "course_family_id": family_id,
                    "qualification_round_ref": str(row["id"]),
                    "requirements_version_ref": version_ref,
                },
                "presentation": {
                    "label": presentation.render_text(
                        "assessment.learner.diploma.result.passed_pending.action"
                    )
                },
            }
        )
    elif credential.get("status") == "revoked":
        # C2 owns the action for the original revoked diploma: a child already
        # opened must be continued or viewed rather than opened a second time.
        actions = await requirements.diploma_actions(
            conn,
            subject_id=str(attempt["user_id"]),
            family_id=family_id,
            credential=legacy if chain is None else chain["credential"],
        )
    return {
        "scope": "family",
        "attempt_id": str(attempt["id"]),
        "submitted_at": attempt["submitted_at"],
        "percent_correct": 100
        * int(attempt["correct_count"])
        // int(attempt["question_count"]),
        "passed": True,
        "credential": credential,
        "diploma_progress": progress,
        "diploma_actions": actions,
    }
