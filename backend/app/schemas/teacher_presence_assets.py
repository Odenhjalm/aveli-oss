from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

PresenceMode = Literal["live_camera", "blur", "background", "presence_image"]
PresenceAssetLibraryStatus = Literal["pending_media", "available", "removed"]
PresenceAssetVisibility = Literal["visible", "hidden", "removed"]


class TeacherPresenceAssetUploadIntentRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=240)
    mime_type: str = Field(min_length=1, max_length=120)
    size_bytes: int = Field(gt=0)
    display_name: str | None = Field(default=None, max_length=120)

    @field_validator("filename", "mime_type", "display_name")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(str(value).split()).strip()
        return normalized or None


class TeacherPresenceAssetUploadIntentResponse(BaseModel):
    presence_asset_id: UUID
    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    upload_method: Literal["PUT"] = "PUT"
    upload_headers: dict[str, str] = Field(default_factory=dict)
    completion_endpoint: str
    expires_at: datetime


class TeacherPresenceAssetProjection(BaseModel):
    presence_asset_id: UUID
    asset_version: int
    display_name: str | None = None
    library_status: PresenceAssetLibraryStatus
    visibility: PresenceAssetVisibility
    sort_order: int
    ready_for_activation: bool
    selected: bool
    active: bool
    render_url: str | None = None
    created_at: datetime
    updated_at: datetime
    removed_at: datetime | None = None


class TeacherPresenceAssetSelectionProjection(BaseModel):
    presence_asset_id: UUID | None = None
    selected_at: datetime | None = None
    preview: "TeacherPresencePreviewProjection"


class TeacherPresencePreviewProjection(BaseModel):
    preview_kind: Literal["none", "selected", "active"]
    presence_asset_id: UUID | None = None
    asset_version: int | None = None
    render_url: str | None = None


class TeacherPresenceActivationProjection(BaseModel):
    activation_history_id: UUID | None = None
    presence_mode: PresenceMode
    presence_asset_id: UUID | None = None
    asset_version: int | None = None
    activation_version: int
    activated_at: datetime | None = None
    render_url: str | None = None


class TeacherPresenceHistoryItem(BaseModel):
    activation_history_id: UUID
    presence_mode: PresenceMode
    presence_asset_id: UUID | None = None
    asset_version: int | None = None
    activation_version: int
    activated_at: datetime


class TeacherPresenceSystemFallbackProjection(BaseModel):
    fallback_kind: Literal["system_default_background"]
    presence_mode: Literal["background"] = "background"
    render_url: str


class TeacherPresenceAssetLibraryProjection(BaseModel):
    teacher_id: UUID
    max_assets: int
    assets: list[TeacherPresenceAssetProjection]
    selected: TeacherPresenceAssetSelectionProjection
    active: TeacherPresenceActivationProjection
    history: list[TeacherPresenceHistoryItem]
    recently_used_presence_asset_ids: list[UUID]
    system_fallback: TeacherPresenceSystemFallbackProjection


class TeacherPresenceAssetSelectionResponse(BaseModel):
    selection: TeacherPresenceAssetSelectionProjection
    library: TeacherPresenceAssetLibraryProjection


class TeacherPresenceAssetOrderRequest(BaseModel):
    presence_asset_ids: list[UUID] = Field(min_length=1, max_length=12)


class TeacherPresenceAssetActivationRequest(BaseModel):
    presence_mode: PresenceMode
    presence_asset_id: UUID | None = None


class TeacherPresenceAssetActivationResponse(BaseModel):
    activation: TeacherPresenceActivationProjection
    library: TeacherPresenceAssetLibraryProjection


class TeacherPresenceAssetDeletionResponse(BaseModel):
    presence_asset_id: UUID
    removed: bool
    media_deletion_delegation: Literal["delegated_not_requested"]
    library: TeacherPresenceAssetLibraryProjection


class PublicSafeTeacherPresenceProjection(BaseModel):
    teacher_id: UUID
    active: TeacherPresenceActivationProjection
    system_fallback: TeacherPresenceSystemFallbackProjection


TeacherPresenceAssetSelectionProjection.model_rebuild()
