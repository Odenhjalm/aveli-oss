from __future__ import annotations

import inspect

from app.repositories import communication_governance as governance_repo
from app.services import communication_governance_service as governance_service
from app.services import notification_contracts


def test_communication_governance_catalog_has_required_cp2_sections() -> None:
    catalog = governance_service.read_governance_catalog()

    assert catalog.version == "cp2.communication_governance.v1"
    assert catalog.communication_categories
    assert catalog.communication_priorities
    assert catalog.policy_families
    assert catalog.channel_policies
    assert catalog.channels
    assert catalog.template_families
    assert catalog.localization_categories
    assert catalog.preference_categories
    assert catalog.scheduling_categories
    assert catalog.quiet_hour_policies
    assert catalog.delivery_policy_references
    assert catalog.audit_categories
    assert catalog.observability_categories
    assert catalog.capability_classifications


def test_governance_reuses_existing_notification_contracts_without_owning_delivery() -> (
    None
):
    catalog = governance_service.read_governance_catalog()
    categories = {record.id for record in catalog.communication_categories}
    governed_channels = {channel.id for channel in catalog.channels}
    policy_by_type = governance_repo.read_legacy_notification_channel_policies()

    assert policy_by_type
    for notification_type in notification_contracts.SUPPORTED_NOTIFICATION_TYPES:
        assert f"legacy_notification.{notification_type}" in categories
        assert set(policy_by_type[notification_type]) <= governed_channels
    assert set(notification_contracts.SUPPORTED_NOTIFICATION_CHANNELS) <= (
        governed_channels
    )
    assert all(policy.delivery_authority is False for policy in catalog.policy_families)


def test_governance_templates_are_presentation_only_and_reuse_canonical_email_layout() -> (
    None
):
    catalog = governance_service.read_governance_catalog()
    template_by_id = {template.id: template for template in catalog.template_families}
    canonical_email = template_by_id["canonical_email"]

    assert canonical_email.presentation_scope == ("email",)
    assert canonical_email.rendering_authority is False
    assert canonical_email.communication_meaning_authority is False
    assert all("canonical_email" in path for path in canonical_email.template_files)
    assert all(
        template_file.is_file()
        for template_file in governance_repo.read_canonical_template_files()
    )


def test_governance_channels_never_own_provider_or_route_authority() -> None:
    catalog = governance_service.read_governance_catalog()

    assert all(channel.provider_authority is False for channel in catalog.channels)
    assert all(
        capability.route_authority is False
        for capability in catalog.capability_classifications
    )
    assert all(
        capability.frontend_authority is False
        for capability in catalog.capability_classifications
    )
    assert {
        "communication_governance.runtime",
        "communication_governance.policy",
        "communication_governance.legacy_notification_substrate",
    } <= {capability.id for capability in catalog.capability_classifications}


def test_governance_validation_proves_no_cp3_or_provider_leakage() -> None:
    result = governance_service.validate_governance_catalog()

    assert result.valid is True
    assert result.record_count > 0
    assert result.authority_leakage_detected is False
    assert result.provider_ownership_detected is False
    assert result.frontend_ownership_detected is False
    assert result.intent_runtime_detected is False
    assert "communication_categories" in result.checked_sections
    assert "capability_classifications" in result.checked_sections


def test_governance_modules_do_not_import_forbidden_runtime_owners() -> None:
    forbidden = (
        "notification_service",
        "notifications_dispatcher_worker",
        "push_provider",
        "email_service",
        "classroom_notification_intent_service",
        "audience_resolution_service",
        "recipient_resolution",
        "channel_routing",
        "delivery_evidence_service",
        "communication_intent_service",
        "communication_campaign_service",
    )
    source_lines = "\n".join(
        (
            inspect.getsource(governance_repo),
            inspect.getsource(governance_service),
        )
    ).splitlines()
    import_lines = "\n".join(
        line for line in source_lines if line.startswith(("import ", "from "))
    )

    for forbidden_name in forbidden:
        assert forbidden_name not in import_lines
