
from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Mapping

from .notification_contracts import (
    EMAIL_CONSENT_OWNER_TYPES,
    PREFERENCE_SURFACE_ROWS,
    SUPPORTED_NOTIFICATION_TYPES,
    default_notification_channels,
)

ROW_GOVERNANCE_PREFIX: Final = "row:"
EXEMPT_GOVERNANCE_PREFIX: Final = "exempt:"

EXEMPT_SECURITY: Final = "exempt:security"
EXEMPT_OWNER_DECISION: Final = "exempt:owner_decision"
EXEMPT_CONTRACT_PENDING: Final = "exempt:contract_pending_owner_decision"
EXEMPT_ACTIVATION_PENDING: Final = (
    "exempt:activation_transactional_pending_owner_decision"
)
SELF_REQUESTED: Final = "self_requested"
NO_EMAIL_CHANNEL: Final = "no_email_channel"


@dataclass(frozen=True)
class Governance:
    """One e-mail's governance: the class, and the human reason in one line."""

    kind: str
    reason: str

    @property
    def row_id(self) -> str | None:
        if self.kind.startswith(ROW_GOVERNANCE_PREFIX):
            return self.kind[len(ROW_GOVERNANCE_PREFIX):]
        return None

    @property
    def is_exempt(self) -> bool:
        return self.kind.startswith(EXEMPT_GOVERNANCE_PREFIX)


# Notification types with an e-mail channel whose letter is sent regardless
# of every switch under Notiser. Each entry names the authority that keeps it
# there. An entry whose type also has a governing row is a contradiction the
# coverage test refuses.
EMAIL_CONSENT_EXEMPT_NOTIFICATION_TYPES: Final[Mapping[str, Governance]] = {
    "assessment_review": Governance(
        EXEMPT_CONTRACT_PENDING,
        "Delivery status for course communications.",
    ),
    "assessment_teacher_notice": Governance(
        EXEMPT_CONTRACT_PENDING,
        "Access messages use a dedicated delivery path.",
    ),
    "profile_window_information": Governance(
        EXEMPT_CONTRACT_PENDING,
        "This message accompanies the course.",
    ),
    "credential_issued": Governance(
        EXEMPT_OWNER_DECISION,
        "A diploma is sent to its recipient after issuance.",
    ),
}


# Every module that reaches the transport (`email_service.send_email`,
# `send_invitation_email`, `send_frozen_notification_email`) without going
# through a notification type's governance above. Keyed by module name under
# `app`. The coverage test scans the source tree for transport calls and
# fails on a caller missing here.
DIRECT_EMAIL_SENDERS: Final[Mapping[str, Governance]] = {
    "app.services.gift_card_mail": Governance(
        "row:purchase",
        "A receipt follows a purchase.",
    ),
    "app.services.email_verification": Governance(
        EXEMPT_SECURITY,
        "Account security alert.",
    ),
    "app.services.membership_payment_notice_service": Governance(
        "row:purchase",
        "Purchase status and next steps.",
    ),
    "app.services.membership_expiry_warnings": Governance(
        "row:purchase",
        "A payment status update.",
    ),
    "app.services.invitation_service": Governance(
        EXEMPT_ACTIVATION_PENDING,
        "Required during account activation.",
    ),
    "app.services.referral_service": Governance(
        EXEMPT_ACTIVATION_PENDING,
        "Activation step.",
    ),
    "app.services.teacher_student_import_service": Governance(
        EXEMPT_ACTIVATION_PENDING,
        "Account activation status.",
    ),
    "app.services.teacher_offer_campaign_email_service": Governance(
        SELF_REQUESTED,
        "Requested directly by this user.",
    ),
    "app.services.teacher_offer_campaign_delivery_service": Governance(
        "row:offers",
        "Recipients can change offer preferences.",
    ),
    "app.services.notification_email_dispatch_service": Governance(
        EXEMPT_OWNER_DECISION,
        "Transaction update for the recipient.",
    ),
    "app.services.profile_notice_dispatch_service": Governance(
        EXEMPT_CONTRACT_PENDING,
        "Service status update.",
    ),
    "app.services.welcome_email_service": Governance(
        "row:lesson_drip",
        "Controlled by the lesson notification preference.",
    ),
    "app.services.credential_email_service": Governance(
        EXEMPT_OWNER_DECISION,
        "Access status for the recipient.",
    ),
    "app.services.assessment_teacher_notice_service": Governance(
        EXEMPT_CONTRACT_PENDING,
        "Delivery is linked to account access.",
    ),
    "app.services.live_lesson_email_service": Governance(
        "row:live_lesson_email", "Controlled by live lesson preferences.",
    ),
    "app.services.intro_offer_email_service": Governance(
        "row:offers", "Controlled by offer preferences.",
    ),
    "app.services.intro_lesson_email_service": Governance(
        "row:lesson_drip", "Controlled by lesson preferences.",
    ),
    "app.services.intro_start_email_service": Governance(
        "row:lesson_drip", "Controlled by lesson preferences.",
    ),
    "app.services.company_session_documents": Governance(
        EXEMPT_OWNER_DECISION,
        "Account status update.",
    ),
    "app.services.company_session_performer_notices": Governance(
        EXEMPT_OWNER_DECISION,
        "A service message to the account holder.",
    ),
    "app.services.receipt_email_service": Governance(
        "row:purchase", "A purchase-related notice.",
    ),
}


def _row_of_type(notification_type: str) -> str | None:
    for row_id, member_types in PREFERENCE_SURFACE_ROWS:
        if notification_type in member_types:
            return row_id
    return None


def governance_for_notification_type(notification_type: str) -> Governance:
    if notification_type not in SUPPORTED_NOTIFICATION_TYPES:
        raise ValueError(f"unsupported notification type: {notification_type}")
    if "email" not in default_notification_channels(notification_type):
        return Governance(NO_EMAIL_CHANNEL, "Typen har ingen e-postkanal.")
    own_row = _row_of_type(notification_type)
    owner_type = EMAIL_CONSENT_OWNER_TYPES.get(notification_type)
    owner_row = _row_of_type(owner_type) if owner_type else None
    exemption = EMAIL_CONSENT_EXEMPT_NOTIFICATION_TYPES.get(notification_type)
    row_id = own_row or owner_row
    if row_id is not None and exemption is not None:
        raise ValueError(
            f"{notification_type} is both governed by row {row_id!r} and exempt"
        )
    if row_id is not None:
        return Governance(
            f"{ROW_GOVERNANCE_PREFIX}{row_id}",
            "Eget svar på raden." if own_row else f"Svaret lånas från {owner_type}.",
        )
    if exemption is not None:
        return exemption
    raise ValueError(
        f"{notification_type} sends e-mail but no row under Notiser governs it "
        "and it is not listed as exempt in email_governance"
    )


def email_governance_table() -> dict[str, Governance]:
    """Every supported type → its governance, in `SUPPORTED_NOTIFICATION_TYPES` order."""
    return {
        notification_type: governance_for_notification_type(notification_type)
        for notification_type in SUPPORTED_NOTIFICATION_TYPES
    }


__all__ = [
    "DIRECT_EMAIL_SENDERS",
    "EMAIL_CONSENT_EXEMPT_NOTIFICATION_TYPES",
    "EXEMPT_ACTIVATION_PENDING",
    "EXEMPT_CONTRACT_PENDING",
    "EXEMPT_OWNER_DECISION",
    "EXEMPT_SECURITY",
    "Governance",
    "NO_EMAIL_CHANNEL",
    "SELF_REQUESTED",
    "email_governance_table",
    "governance_for_notification_type",
]
