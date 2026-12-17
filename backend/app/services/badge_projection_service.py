
from __future__ import annotations

from typing import Any

from ..repositories import assessments as assessments_repo
from ..repositories import credentials as credentials_repo
from ..repositories import course_achievement_projection as achievements_repo
from . import assessment_presentation_service as presentation, credential_service
from .credential_email_service import format_issue_date
from .text_catalog_service import (
    CREDENTIAL_CONSENT_TEXT_VERSION,
)

SURFACE_LIT = False

BADGE_KIND_COURSE = "course"
BADGE_KIND_DIPLOMA = "diploma"

DECISION_SHOWN = "shown"
DECISION_HIDDEN = "hidden"
DECISIONS = frozenset({DECISION_SHOWN, DECISION_HIDDEN})

REFUSAL_DECISION_UNKNOWN = "decision_unknown"
REFUSAL_CONSENT_TEXT_VERSION_UNKNOWN = "consent_text_version_unknown"
REFUSAL_ACCESS_DENIED = "access_denied"


class VisibilityDecisionRefusedError(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"visibility decision refused: {reason}")
        self.reason = reason


def _label(text_id: str, **args: str | int) -> str:
    return presentation.render_text(text_id, facts=args)


async def course_badges(*, user_id: str, conn: Any | None = None) -> list[dict[str, Any]]:
    badges: list[dict[str, Any]] = []
    for achievement in await achievements_repo.list_user_achievements(user_id=user_id, conn=conn):
        title = achievement["course_title"]
        earned_at = achievement["achieved_at"]
        if not isinstance(title, str) or not title.strip():
            raise RuntimeError("course achievement historical title missing")
        if any(achievement[key] is None for key in ("id", "course_id", "course_family_id", "achieved_at")):
            raise RuntimeError("course achievement historical identity missing")
        badges.append({
            "kind": BADGE_KIND_COURSE,
            "achievement_id": str(achievement["id"]),
            "course_id": str(achievement["course_id"]),
            "course_family_id": str(achievement["course_family_id"]),
            "title": title,
            "date": earned_at,
            "label": _label("credential.badges.course_badge", kurs=title, datum=format_issue_date(earned_at)),
        })
    return badges


async def diploma_badges(*, user_id: str, conn: Any | None = None) -> list[dict[str, Any]]:
    """The learner's active credentials as badges (Law 10); date and version always present (Law 6)."""
    badges: list[dict[str, Any]] = []
    for credential in await credentials_repo.list_user_credentials(
        user_id=user_id, conn=conn, active_subject_only=True,
    ):
        if credential.get("status") == credential_service.STATUS_REVOKED:
            continue
        if not credential.get("assessment_version_id") or not credential.get("course_family_id"):
            raise credential_service.CredentialResultUnavailableError()
        version = await assessments_repo.get_version(
            version_id=str(credential["assessment_version_id"]), conn=conn
        )
        if (not version or str(version.get("id")) != str(credential["assessment_version_id"])
                or type(version.get("version")) is not int or version["version"] <= 0):
            raise credential_service.CredentialResultUnavailableError()
        original = credential_service.credential_summary(credential, assessment_version=version["version"])
        issued_at = original["issued_at"]
        badges.append(
            {
                "kind": BADGE_KIND_DIPLOMA,
                "course_family_id": str(credential["course_family_id"]),
                "title": original["title"],
                "date": issued_at,
                "credential_number": original["credential_number"],
                "assessment_version": original["assessment_version"],
                "label": _label(
                    "credential.badges.diploma_badge",
                    titel=original["title"],
                    datum=format_issue_date(issued_at),
                    version=original["assessment_version"],
                    nummer=original["credential_number"],
                ),
            }
        )
    return badges


async def badges_visible(*, user_id: str, conn: Any | None = None) -> bool | None:
    """The recorded choice: None without a row (hidden), else the flag (Law 9)."""
    row = await credentials_repo.get_visibility(user_id=user_id, conn=conn)
    if row is None:
        return None
    return bool(row["show_badges"])


async def project_badges(*, user_id: str, conn: Any | None = None) -> dict[str, Any]:
    """What the profile read composes: ``badges`` and ``badges_visible`` (PPX §3)."""
    return {
        "badges": await diploma_badges(user_id=user_id, conn=conn)
        + await course_badges(user_id=user_id, conn=conn),
        "badges_visible": await badges_visible(user_id=user_id, conn=conn),
    }


async def record_visibility_decision(
    *, user_id: str, decision: str, consent_text_version: int
) -> dict[str, Any]:
    normalized = str(decision or "").strip()
    if normalized not in DECISIONS:
        raise VisibilityDecisionRefusedError(REFUSAL_DECISION_UNKNOWN)
    if int(consent_text_version) != CREDENTIAL_CONSENT_TEXT_VERSION:
        raise VisibilityDecisionRefusedError(REFUSAL_CONSENT_TEXT_VERSION_UNKNOWN)
    try:
        consent = await credentials_repo.record_visibility_decision(
            user_id=user_id,
            decision=normalized,
            consent_text_version=CREDENTIAL_CONSENT_TEXT_VERSION,
        )
    except credentials_repo.CredentialSubjectInactiveError as exc:
        raise VisibilityDecisionRefusedError(REFUSAL_ACCESS_DENIED) from exc
    return {
        "badges_visible": normalized == DECISION_SHOWN,
        "consent_text_version": CREDENTIAL_CONSENT_TEXT_VERSION,
        "decided_at": consent["decided_at"],
    }
