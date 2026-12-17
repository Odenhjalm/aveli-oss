from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class AccountDeletionTargetSnapshot(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    auth_user_exists: bool
    auth_subject_exists: bool
    profile_exists: bool
    auth_email: str | None = None
    subject_email: str | None = None
    display_name: str | None = None
    role: str | None = None
    onboarding_state: str | None = None
    auth_deleted_at: datetime | None = None
    auth_banned_until: datetime | None = None
    subject_deletion_state: str | None = None
    subject_tombstoned_at: datetime | None = None
    profile_deletion_state: str | None = None
    profile_anonymized_at: datetime | None = None


class AccountDeletionDependencyEvidence(BaseModel):
    surface: str
    classification: str
    row_count: int | None
    blocking: bool
    note: str | None = None


class AccountDeletionMediaAssetEvidence(BaseModel):
    media_asset_id: UUID
    media_type: str
    purpose: str
    state: str
    owner_user_id: UUID | None = None
    original_object_path: str | None = None
    playback_object_path: str | None = None
    playback_format: str | None = None


class AccountDeletionStorageReferenceEvidence(BaseModel):
    bucket: str
    storage_path: str
    exists: bool | None
    content_type: str | None = None
    size_bytes: int | None = None
    public: bool | None = None


class AccountDeletionForeignKeyEvidence(BaseModel):
    parent_relation: str
    child_relation: str
    constraint_name: str
    on_delete: str
    child_columns: list[str]


class AccountDeletionSoftReferenceEvidence(BaseModel):
    relation_name: str
    reference_name: str
    row_count: int | None


class AccountDeletionDryRunReadiness(BaseModel):
    safe_to_open_deletion_request: bool
    safe_to_execute_deletion: bool
    execution_enabled: bool
    execution_blockers: list[str]
    stop_conditions: list[str]


class AccountDeletionDryRunMutationPolicy(BaseModel):
    mutation_mode: str
    mutations_performed: list[str]
    deletes_performed: bool
    anonymization_performed: bool
    token_revocation_performed: bool
    storage_removal_performed: bool


class AccountDeletionDryRunResponse(BaseModel):
    dry_run_digest: str
    dry_run_generated_at: datetime
    target: AccountDeletionTargetSnapshot
    dependencies: list[AccountDeletionDependencyEvidence]
    media_assets: list[AccountDeletionMediaAssetEvidence]
    storage_references: list[AccountDeletionStorageReferenceEvidence]
    storage_catalog_available: bool
    foreign_keys: list[AccountDeletionForeignKeyEvidence]
    soft_references: list[AccountDeletionSoftReferenceEvidence]
    append_only_evidence: dict[str, Any]
    billing_projection: dict[str, Any] | None = None
    readiness: AccountDeletionDryRunReadiness
    mutation_policy: AccountDeletionDryRunMutationPolicy


class AccountDeletionExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run_digest: str = Field(min_length=64, max_length=64)
    request_reason: str | None = Field(default=None, min_length=1, max_length=500)
    provider_auth_missing_confirmed: bool = False


class AccountDeletionExecutionVerification(BaseModel):
    subject_tombstoned: bool
    profile_anonymized: bool
    active_refresh_tokens: int | None
    active_user_devices: int | None = None
    profile_media_placements: int | None
    pending_notification_deliveries: int | None = None
    pending_push_device_deliveries: int | None = None
    active_notification_preferences: int | None = None
    media_assets_preserved: bool
    storage_references_preserved: bool
    auth_events_preserved: bool
    commerce_evidence_preserved: bool = True
    premium_access_relinquished: bool = False
    membership_access_closed: bool = False
    media_pipeline_events_preserved: bool
    provider_auth_disabled: bool | None = None
    provider_auth_verified: bool | None = None
    verified: bool
    failures: list[str]


class AccountDeletionExecuteResponse(BaseModel):
    request_id: UUID
    target_user_id: UUID
    dry_run_digest: str
    execution_enabled: bool
    lifecycle_events: list[str]
    mutations_performed: list[str]
    deletes_performed: bool
    storage_removal_performed: bool
    media_lifecycle_cleanup_requested: bool
    provider_auth_action: str
    verification: AccountDeletionExecutionVerification


class AccountDeletionSelfServiceItem(BaseModel):
    code: str
    surface: str
    severity: Literal["blocking", "action_required", "notice", "info"]
    row_count: int | None = None
    authority: str
    resolution: str
    message: str
    action: str | None = None


class AccountDeletionSelfServiceBlocker(AccountDeletionSelfServiceItem):
    severity: Literal["blocking"] = "blocking"


class AccountDeletionSelfServicePreflightResponse(BaseModel):
    status: Literal["eligible", "blocked"]
    can_execute: bool
    request_id: UUID | None = None
    preflight_digest: str = Field(min_length=64, max_length=64)
    generated_at: datetime
    subject_state: str
    blockers: list[AccountDeletionSelfServiceBlocker]
    hard_blockers: list[AccountDeletionSelfServiceBlocker]
    temporary_blockers: list[AccountDeletionSelfServiceItem]
    archival_notices: list[AccountDeletionSelfServiceItem]
    informational_notices: list[AccountDeletionSelfServiceItem]
    requires_premium_access_relinquish_acknowledgement: bool = False
    dependency_summary: list[AccountDeletionDependencyEvidence]
    stop_conditions: list[str]
    execution_enabled: bool
    execution_blockers: list[str]
    requires_reauthentication: bool = False


class AccountDeletionSelfServiceExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preflight_digest: str = Field(min_length=64, max_length=64)
    premium_access_relinquish_acknowledged: bool = False
    password: SecretStr | None = Field(default=None, max_length=256)


class AccountDeletionSelfServiceExecuteResponse(BaseModel):
    status: Literal["completed", "executing", "recovery_required", "blocked"]
    request_id: UUID | None = None
    target_user_id: UUID
    preflight_digest: str = Field(min_length=64, max_length=64)
    clear_auth: bool
    route: Literal["landing"]
    replay: bool = False
    lifecycle_status: str | None = None
    request_status: str | None = None
    request_status_drift: bool = False
    subject_state: str | None = None
    failure_reasons: list[str] = Field(default_factory=list)
    lifecycle_events: list[str]
    mutations_performed: list[str]
    deletes_performed: bool
    storage_removal_performed: bool
    media_lifecycle_cleanup_requested: bool
    provider_auth_action: str
    verification: AccountDeletionExecutionVerification


class AccountDeletionLifecycleProjection(BaseModel):
    request_id: UUID | None = None
    subject_user_id: UUID
    requested_by_user_id: UUID | None = None
    requested_at: datetime | None = None
    first_event_at: datetime | None = None
    last_event_at: datetime | None = None
    completed_at: datetime | None = None
    stopped_at: datetime | None = None
    status: Literal[
        "not_requested",
        "blocked",
        "executing",
        "recovery_required",
        "completed",
    ]
    request_status: str | None = None
    request_status_drift: bool = False
    subject_state: str
    event_count: int = 0
    lifecycle_events: list[str] = Field(default_factory=list)
    failure_reasons: list[str] = Field(default_factory=list)
    active_refresh_tokens: int | None = None
    active_user_devices: int | None = None
    pending_notification_deliveries: int | None = None
    pending_push_device_deliveries: int | None = None
    provider_auth_disabled: bool | None = None
    provider_auth_verified: bool | None = None
    verification_completed: bool = False
    execution_completed: bool = False
    operator_recovery_completed: bool = False
    clear_auth: bool = True
    route: Literal["landing"] = "landing"


class AccountDeletionOperatorMarkRecoveredRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_note: str | None = Field(default=None, max_length=1000)


class AccountDeletionOperatorStuckRequestSummary(BaseModel):
    request_id: UUID
    subject_user_id: UUID
    request_status: str
    requested_at: datetime
    last_event_at: datetime | None = None
    stuck_seconds: int | None = None


class AccountDeletionOperatorStuckResponse(BaseModel):
    requests: list[AccountDeletionOperatorStuckRequestSummary]
