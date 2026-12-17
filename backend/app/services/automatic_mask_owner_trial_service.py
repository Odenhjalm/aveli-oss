
from __future__ import annotations

import time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from ..config import settings
from . import classroom_projection_service

CANDIDATE_VERSION = "rf-memory-web-v1"
VALIDITY_MS = 5 * 60 * 1000


class AutomaticMaskOwnerTrialTexts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: str = "Automatisk föremålsmask – ägarprov"
    description: str = (
        "Diagnostiskt prov i fem minuter. Masken har kvar kända fel. "
        "Kontrollera person och föremål innan andra deltar."
    )
    start: str = "Prova automatisk föremålsmask"
    stop: str = "Återgå till vanlig bakgrundseffekt"
    preparing: str = "Förbereder automatisk föremålsmask…"
    active: str = "Automatisk föremålsmask är vald för detta ägarprov."
    failed: str = "Ägarprovet kunde inte starta. Vanlig kamera är tillgänglig."
    expired: str = "Ägarprovet har avslutats. Välj det igen för ett nytt prov."


class AutomaticMaskOwnerTrialSurface(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    state: Literal["available", "unavailable"] = "unavailable"
    candidate_version: Literal["rf-memory-web-v1"] | None = None
    expires_at_ms: int | None = None
    texts: AutomaticMaskOwnerTrialTexts = AutomaticMaskOwnerTrialTexts()


async def read_owner_trial(
    *, classroom_id: str, authenticated_subject_id: str
) -> AutomaticMaskOwnerTrialSurface:
    """The route authenticates; the service reuses actual Classroom authority.

    This creates no role, membership, model distribution right or persisted
    grant. Unknown configuration and denied/missing authority expose no choice.
    """
    unavailable = AutomaticMaskOwnerTrialSurface()
    if (
        not settings.automatic_mask_owner_trial_enabled
        or settings.automatic_mask_owner_trial_version != CANDIDATE_VERSION
    ):
        return unavailable
    try:
        configured_owner = UUID(settings.automatic_mask_owner_trial_subject_id)
        authenticated_subject = UUID(authenticated_subject_id)
    except (ValueError, TypeError, AttributeError):
        return unavailable
    if configured_owner != authenticated_subject:
        return unavailable

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=str(authenticated_subject),
        subject_role="teacher",
        app_entry_allowed=True,
    )
    if evaluation is None or not (
        evaluation.access.allowed
        and evaluation.access.role == "teacher"
        and evaluation.access.authority_source
        == "teacher_rights_course_family_ownership"
    ):
        return unavailable
    return AutomaticMaskOwnerTrialSurface(
        state="available",
        candidate_version=CANDIDATE_VERSION,
        expires_at_ms=int(time.time() * 1000) + VALIDITY_MS,
    )
