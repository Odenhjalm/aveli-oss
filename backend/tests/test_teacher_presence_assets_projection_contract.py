from __future__ import annotations

from app.schemas.teacher_presence_assets import (
    PublicSafeTeacherPresenceProjection,
    TeacherPresenceActivationProjection,
    TeacherPresenceAssetLibraryProjection,
    TeacherPresenceAssetProjection,
    TeacherPresenceAssetSelectionProjection,
    TeacherPresenceHistoryItem,
    TeacherPresencePreviewProjection,
)


def test_teacher_presence_asset_projections_do_not_expose_media_or_storage_truth() -> None:
    forbidden_fields = {
        "media_asset_id",
        "media_state",
        "media_purpose",
        "storage_bucket",
        "storage_path",
        "object_path",
        "signed_url",
        "upload_endpoint",
        "completion_endpoint",
        "playback_object_path",
        "processing_state",
    }
    projection_models = (
        TeacherPresenceAssetProjection,
        TeacherPresenceAssetLibraryProjection,
        TeacherPresenceAssetSelectionProjection,
        TeacherPresenceActivationProjection,
        TeacherPresencePreviewProjection,
        TeacherPresenceHistoryItem,
        PublicSafeTeacherPresenceProjection,
    )

    for model in projection_models:
        assert forbidden_fields.isdisjoint(model.model_fields), model.__name__
