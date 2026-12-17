
from __future__ import annotations

from fastapi import HTTPException, status

from .assessment_presentation_service import compose_refusal

ASSESSMENT_SURFACES_LIT = True

NOT_LIT_DETAIL = "assessment_surface_not_lit"


def refuse_until_lit(*, surface: str = "learner") -> None:
    """DCSA01: retain the dark boundary with a complete neutral catalog message."""
    if not ASSESSMENT_SURFACES_LIT:
        text_id = {
            "learner": "assessment.learner.refused.surface_not_lit",
            "studio": "assessment.learner.refused.surface_not_lit",
            "operator": "assessment.learner.refused.surface_not_lit",
            "verification": "credential.verify.unavailable",
        }[surface]
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=compose_refusal(NOT_LIT_DETAIL, text_id=text_id),
            headers={"Cache-Control": "no-store"},
        )
