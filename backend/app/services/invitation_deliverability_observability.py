from __future__ import annotations

from typing import Any

from ..repositories.invitations import InvitationRepository


async def read_invitation_deliverability_counts(
    repository: InvitationRepository | None = None,
) -> dict[str, int]:
    repo = repository or InvitationRepository()
    counts = await repo.read_deliverability_counts()
    return _normalize_counts(counts)


def _normalize_counts(counts: dict[str, Any]) -> dict[str, int]:
    return {
        "active_total": int(counts.get("active_total") or 0),
        "business_active_total": int(counts.get("business_active_total") or 0),
        "undeliverable_active_total": int(
            counts.get("undeliverable_active_total") or 0
        ),
        "replacement_required_total": int(
            counts.get("replacement_required_total") or 0
        ),
        "email_delivery_failed_total": int(
            counts.get("email_delivery_failed_total") or 0
        ),
        "plaintext_token_not_persisted_total": int(
            counts.get("plaintext_token_not_persisted_total") or 0
        ),
    }


__all__ = ["read_invitation_deliverability_counts"]
