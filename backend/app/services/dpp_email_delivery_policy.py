
from ..config import settings

NOTIFICATION_TYPES = (
    "credential_issued",
    "assessment_review",
    "assessment_teacher_notice",
)
PAUSED_REASON = "dpp_email_delivery_paused"


def delivery_paused(notification_type: str | None = None) -> bool:
    """Read the single process-owned pause; unrelated communication is outside it."""
    return bool(settings.dpp_email_delivery_paused) and (
        notification_type is None or notification_type in NOTIFICATION_TYPES
    )
