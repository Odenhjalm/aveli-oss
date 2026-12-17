from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..repositories import communication_governance as governance_repo
from ..schemas.communication_governance import (
    CommunicationGovernanceCatalog,
    CommunicationGovernanceValidationResult,
)


class CommunicationGovernanceError(RuntimeError):
    pass


def _all_sections() -> tuple[str, ...]:
    return (
        "communication_categories",
        "communication_priorities",
        "policy_families",
        "channel_policies",
        "channels",
        "template_families",
        "localization_categories",
        "preference_categories",
        "scheduling_categories",
        "quiet_hour_policies",
        "delivery_policy_references",
        "audit_categories",
        "observability_categories",
        "capability_classifications",
    )


def _section_records(
    catalog: CommunicationGovernanceCatalog,
    section: str,
) -> tuple[Any, ...]:
    value = getattr(catalog, section)
    return tuple(value)


def _ensure_unique_ids(
    records: Iterable[Any],
    *,
    section: str,
) -> int:
    seen: set[str] = set()
    count = 0
    for record in records:
        count += 1
        if record.id in seen:
            raise CommunicationGovernanceError(
                f"duplicate communication governance id in {section}: {record.id}"
            )
        seen.add(record.id)
    return count


def _provider_ownership_detected(
    catalog: CommunicationGovernanceCatalog,
) -> bool:
    if any(channel.provider_authority for channel in catalog.channels):
        return True
    return any(
        template.rendering_authority or template.communication_meaning_authority
        for template in catalog.template_families
    )


def _frontend_ownership_detected(
    catalog: CommunicationGovernanceCatalog,
) -> bool:
    return any(
        capability.frontend_authority
        for capability in catalog.capability_classifications
    )


def _authority_leakage_detected(
    catalog: CommunicationGovernanceCatalog,
) -> bool:
    forbidden_owner_fragments = (
        "communication_intent",
        "recipient_resolution",
        "channel_routing",
        "delivery_authority",
        "evidence_authority",
        "history_authority",
        "recovery_authority",
        "provider",
        "frontend",
    )
    for section in _all_sections():
        for record in _section_records(catalog, section):
            owner = str(record.authority_owner).lower()
            if any(fragment in owner for fragment in forbidden_owner_fragments):
                return True
    return False


def _intent_runtime_detected(
    catalog: CommunicationGovernanceCatalog,
) -> bool:
    for section in _all_sections():
        for record in _section_records(catalog, section):
            consumes = {str(item).lower() for item in record.consumes}
            if (
                record.id.startswith(("communication_intent.", "intent."))
                or "communication_intent_authority" in consumes
            ):
                return True
    return False


def read_governance_catalog() -> CommunicationGovernanceCatalog:
    return CommunicationGovernanceCatalog.model_validate(
        governance_repo.read_governance_catalog()
    )


def validate_governance_catalog() -> CommunicationGovernanceValidationResult:
    catalog = read_governance_catalog()
    record_count = 0
    for section in _all_sections():
        record_count += _ensure_unique_ids(
            _section_records(catalog, section),
            section=section,
        )

    for template_file in governance_repo.read_canonical_template_files():
        if not template_file.is_file():
            raise CommunicationGovernanceError(
                f"canonical communication template file missing: {template_file}"
            )

    legacy_channel_policies = governance_repo.read_legacy_notification_channel_policies()
    governed_channels = {channel.id for channel in catalog.channels}
    for notification_type, channels in legacy_channel_policies.items():
        if not channels:
            raise CommunicationGovernanceError(
                f"legacy notification type has no governed channels: {notification_type}"
            )
        missing_channels = set(channels) - governed_channels
        if missing_channels:
            raise CommunicationGovernanceError(
                "legacy notification type references ungoverned channels: "
                f"{notification_type} -> {sorted(missing_channels)}"
            )

    provider_ownership = _provider_ownership_detected(catalog)
    frontend_ownership = _frontend_ownership_detected(catalog)
    authority_leakage = _authority_leakage_detected(catalog)
    intent_runtime = _intent_runtime_detected(catalog)
    valid = not (
        authority_leakage
        or provider_ownership
        or frontend_ownership
        or intent_runtime
    )
    return CommunicationGovernanceValidationResult(
        version=catalog.version,
        valid=valid,
        checked_sections=_all_sections(),
        record_count=record_count,
        authority_leakage_detected=authority_leakage,
        provider_ownership_detected=provider_ownership,
        frontend_ownership_detected=frontend_ownership,
        intent_runtime_detected=intent_runtime,
    )


__all__ = [
    "CommunicationGovernanceError",
    "read_governance_catalog",
    "validate_governance_catalog",
]
