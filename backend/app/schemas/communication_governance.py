from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class CommunicationGovernanceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    authority_owner: str = Field(min_length=1)
    lifecycle: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    consumes: tuple[str, ...] = ()
    never_owns: tuple[str, ...] = ()


class CommunicationChannelGovernance(CommunicationGovernanceRecord):
    channel_kind: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    provider_authority: bool = False


class CommunicationTemplateFamilyGovernance(CommunicationGovernanceRecord):
    presentation_scope: tuple[str, ...] = ()
    template_files: tuple[str, ...] = ()
    rendering_authority: bool = False
    communication_meaning_authority: bool = False


class CommunicationPolicyGovernance(CommunicationGovernanceRecord):
    required_reach_state: str = Field(min_length=1)
    allowed_recovery_policy: str = Field(min_length=1)
    delivery_authority: bool = False


class CommunicationCapabilityGovernance(CommunicationGovernanceRecord):
    capability_kind: str = Field(min_length=1)
    route_authority: bool = False
    frontend_authority: bool = False


class CommunicationGovernanceCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    communication_categories: tuple[CommunicationGovernanceRecord, ...]
    communication_priorities: tuple[CommunicationGovernanceRecord, ...]
    policy_families: tuple[CommunicationPolicyGovernance, ...]
    channel_policies: tuple[CommunicationGovernanceRecord, ...]
    channels: tuple[CommunicationChannelGovernance, ...]
    template_families: tuple[CommunicationTemplateFamilyGovernance, ...]
    localization_categories: tuple[CommunicationGovernanceRecord, ...]
    preference_categories: tuple[CommunicationGovernanceRecord, ...]
    scheduling_categories: tuple[CommunicationGovernanceRecord, ...]
    quiet_hour_policies: tuple[CommunicationGovernanceRecord, ...]
    delivery_policy_references: tuple[CommunicationGovernanceRecord, ...]
    audit_categories: tuple[CommunicationGovernanceRecord, ...]
    observability_categories: tuple[CommunicationGovernanceRecord, ...]
    capability_classifications: tuple[CommunicationCapabilityGovernance, ...]


class CommunicationGovernanceValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    valid: bool
    checked_sections: tuple[str, ...]
    record_count: int
    authority_leakage_detected: bool
    provider_ownership_detected: bool
    frontend_ownership_detected: bool
    intent_runtime_detected: bool
