
from __future__ import annotations

from typing import Any, Mapping

from ..repositories import assessments as assessments_repo
from ..repositories import credentials as credentials_repo
from . import credential_conduct_service
from .assessment_presentation_service import compose_presentation, compose_refusal


def approved_title(definition: Mapping[str, Any] | None) -> bool:
    return bool(
        definition
        and definition.get("title_status") == "approved"
        and definition.get("title_approved_by")
        and definition.get("title_approved_at")
        and str(definition.get("title") or "").strip()
    )


def recorded_second_reading(version: Mapping[str, Any] | None) -> bool:
    return bool(
        version
        and version.get("operator_approved_by")
        and version.get("operator_approved_at")
        and version.get("question_bank_hash")
        and version.get("lesson_ids")
    )


def definition_refusals(
    definition: Mapping[str, Any] | None,
    *,
    assessment_id: str,
    require_active: bool,
) -> list[str]:
    if definition is None:
        return ["definition_missing"]
    reasons: list[str] = []
    if not approved_title(definition):
        reasons.append("title_not_approved")
    if not str(definition.get("examiner_signature_name") or "").strip():
        reasons.append("signature_missing")
    if not definition.get("quality_assurance_confirmed_at") or not definition.get("quality_assurance_confirmed_by"):
        reasons.append("quality_assurance_missing")
    if str(definition.get("family_assessment_id")) != assessment_id:
        reasons.append("assessment_not_bound")
    if not definition.get("examiner_user_id"):
        reasons.append("definition_inactive" if require_active else "examiner_missing")
    if require_active and not definition.get("active") and "definition_inactive" not in reasons:
        reasons.append("definition_inactive")
    return reasons


async def project(
    *,
    assessment: Mapping[str, Any],
    version: Mapping[str, Any] | None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Project administrative readiness for the caller's selected version.

    The start gate supplies the latest publication, including its retirement fact.
    Current family size belongs to that gate. It must not become an additional
    issuance condition for a previously accepted attempt on its own pinned version.
    """
    definition = await credentials_repo.get_definition(
        course_family_id=str(assessment["course_family_id"]), conn=conn
    )
    reasons = definition_refusals(
        definition, assessment_id=str(assessment["id"]), require_active=True
    )
    if version is None or not version.get("published_at") or not recorded_second_reading(version):
        reasons.append("version_not_approved")
    if str(assessment.get("status")) == "retired" or (version or {}).get("retired_at"):
        reasons.append("version_retired")
    if not await assessments_repo.list_published_aveli_conduct_questions(conn=conn):
        reasons.append("aveli_part_missing")
    if credential_conduct_service.current_approved_version() is None:
        reasons.append("conduct_unavailable")
    return {
        "state": "blocked" if reasons else "ready",
        **({
            "presentation": compose_presentation({
                "title": ("assessment.learner.administration.title", {}),
                "body": ("assessment.learner.administration.body", {}),
            }),
        } if reasons else {}),
        "refusals": [
            compose_refusal(code, text_id=f"assessment.learner.administration.{code}")
            for code in reasons
        ],
    }
