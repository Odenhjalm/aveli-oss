
from __future__ import annotations

import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

from ..config import settings
from ..db import pool
from ..repositories import gathering_recording_media as media_repository
from .gathering_recording_media_delivery import (
    MEMBER_URI_TEMPLATE_TOKEN,
    RecordingMediaDeliveryAdapterFailure,
    RecordingMediaDeliveryFailure,
    RecordingMediaDeliveryRequest,
    RecordingMediaDeliveryService,
    RecordingMediaOutputFamilyResolver,
    RecordingMediaStorageGateway,
)
from .gathering_recording_media_delivery_adapters import (
    ProtectedLocalRecordingMediaDeliveryGateway,
    RepositoryRecordingMediaOutputFamilyResolver,
)
from .gathering_recording_media_storage import ProtectedRecordingMediaStorage
from .learner_replay_surface_service import LearnerReplayMediaDelivery
from .recording_source_object_storage import (
    RecordingSourceObjectStorageClient,
    RecordingSourceObjectStorageError,
    RecordingSourceS3Settings,
)

logger = logging.getLogger(__name__)

# The relative member form the manifest rewrite emits on the learner path
# (CG11-6D §4.3 as §4.8 corrects it): a query parameter on the registered
# route template, resolved by HLS clients against the playlist's own URL —
# it carries no classroom id, no replay id, and no coordinate of any kind.
LEARNER_REPLAY_MEMBER_URI_TEMPLATE = "media?member=" + MEMBER_URI_TEMPLATE_TOKEN

REASON_DELIVERY_STORAGE_UNCONFIGURED = "learner_replay_delivery_storage_unconfigured"


def _capability_digest(nonce: str) -> str:
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class _AudienceDeliveryCapability:
    learner_subject_id: str
    classroom_id: str
    replay_id: str
    media_id: str
    processing_attempt_id: str
    output_family_id: str
    nonce: str = field(repr=False)


class LearnerReplayAudienceAuthorizer:
    """Mints one in-process capability for one exact governed delivery.

    Single-use issuance prevents an audience capability from becoming a
    durable delivery grant — the property the readiness authorizer's
    consumption step was written to protect, inherited here.
    """

    def __init__(self) -> None:
        self._issued: dict[str, tuple[str, str, str, str, str, str]] = {}

    def issue(
        self,
        *,
        learner_subject_id: str,
        classroom_id: str,
        replay_id: str,
        media_id: str,
        processing_attempt_id: str,
        output_family_id: str,
    ) -> object:
        nonce = secrets.token_urlsafe(32)
        self._issued[_capability_digest(nonce)] = (
            learner_subject_id,
            classroom_id,
            replay_id,
            media_id,
            processing_attempt_id,
            output_family_id,
        )
        return _AudienceDeliveryCapability(
            learner_subject_id,
            classroom_id,
            replay_id,
            media_id,
            processing_attempt_id,
            output_family_id,
            nonce,
        )

    async def authorize(self, request: RecordingMediaDeliveryRequest) -> None:
        capability = request.authorization_context
        if request.purpose != "governed_delivery" or not isinstance(
            capability, _AudienceDeliveryCapability
        ):
            raise RecordingMediaDeliveryAdapterFailure(
                "rejected",
                "recording_media_delivery_audience_capability_required",
            )
        expected = self._issued.get(_capability_digest(capability.nonce))
        actual = (
            capability.learner_subject_id,
            capability.classroom_id,
            capability.replay_id,
            request.media_id,
            request.processing_attempt_id,
            request.output_family_id,
        )
        capability_lineage = (
            capability.learner_subject_id,
            capability.classroom_id,
            capability.replay_id,
            capability.media_id,
            capability.processing_attempt_id,
            capability.output_family_id,
        )
        if (
            expected is None
            or expected != actual
            or capability_lineage != actual
            or not all(actual)
        ):
            raise RecordingMediaDeliveryAdapterFailure(
                "rejected",
                "recording_media_delivery_audience_capability_invalid",
            )
        # Single-use, consumed on the accept path alone: one delivery per
        # proof, and a replayed capability is refused as foreign.
        del self._issued[_capability_digest(capability.nonce)]


def _media_object_storage_settings() -> RecordingSourceS3Settings:
    return RecordingSourceS3Settings(
        endpoint_url=settings.recording_source_s3_endpoint_url,
        region=settings.recording_source_s3_region,
        bucket=settings.recording_media_s3_bucket,
        access_key_id=settings.recording_source_s3_access_key_id,
        secret_access_key=settings.recording_source_s3_secret_access_key,
    )


def _protected_media_storage() -> ProtectedRecordingMediaStorage:
    return ProtectedRecordingMediaStorage(
        store=RecordingSourceObjectStorageClient(_media_object_storage_settings()),
        work_root=Path(settings.recording_media_work_root),
    )


async def _current_family_ids(media_id: str) -> Mapping[str, Any] | None:
    async with pool.connection() as conn:
        return await media_repository.load_current_delivery_family_ids(
            media_id=media_id, conn=conn
        )


async def _refuse_without_storage(
    *,
    classroom_id: str,
    replay_id: str,
    media_asset_id: str,
    learner_subject_id: str = "",
    member_reference: str | None = None,
) -> LearnerReplayMediaDelivery | None:
    """The provider installed when the governed container is not configured.

    Same seam shape as the real provider, and the same learner answer as every
    refusal (`None` → a plain `404`); the difference is the operator line it
    emits, so that a process which cannot deliver is never read as an empty
    audience nor as an unwired seam.
    """

    del classroom_id, replay_id, media_asset_id, learner_subject_id, member_reference
    logger.warning(REASON_DELIVERY_STORAGE_UNCONFIGURED)
    return None


def build_learner_replay_delivery_provider(
    *,
    family_ids_read: (
        Callable[[str], Awaitable[Mapping[str, Any] | None]] | None
    ) = None,
    resolver: RecordingMediaOutputFamilyResolver | None = None,
    storage_gateway: RecordingMediaStorageGateway | None = None,
) -> Callable[..., Awaitable[LearnerReplayMediaDelivery | None]]:

    audience_authorizer = LearnerReplayAudienceAuthorizer()
    gateway: RecordingMediaStorageGateway
    if storage_gateway is not None:
        gateway = storage_gateway
    else:
        try:
            gateway = ProtectedLocalRecordingMediaDeliveryGateway(
                storage=_protected_media_storage()
            )
        except RecordingSourceObjectStorageError:
            # No governed container in this process: install the refusing
            # provider rather than let the startup composition fall over, and
            # say so once here and once per refused delivery (see the reason
            # code's comment). Nothing about the audience is decided here.
            logger.warning(REASON_DELIVERY_STORAGE_UNCONFIGURED)
            return _refuse_without_storage
    service = RecordingMediaDeliveryService(
        authorizer=audience_authorizer,
        resolver=(
            resolver
            if resolver is not None
            else RepositoryRecordingMediaOutputFamilyResolver()
        ),
        storage_gateway=gateway,
        member_uri_template=LEARNER_REPLAY_MEMBER_URI_TEMPLATE,
    )
    ids_read = family_ids_read if family_ids_read is not None else _current_family_ids

    async def deliver_learner_replay_media(
        *,
        classroom_id: str,
        replay_id: str,
        media_asset_id: str,
        learner_subject_id: str = "",
        member_reference: str | None = None,
    ) -> LearnerReplayMediaDelivery | None:
        subject = str(learner_subject_id or "").strip()
        if not subject:
            # No subject, no audience proof, no bytes — fail closed.
            return None
        ids = await ids_read(str(media_asset_id))
        if ids is None:
            return None
        attempt_id = str(ids["processing_attempt_id"])
        family_id = str(ids["output_family_id"])
        capability = audience_authorizer.issue(
            learner_subject_id=subject,
            classroom_id=str(classroom_id),
            replay_id=str(replay_id),
            media_id=str(media_asset_id),
            processing_attempt_id=attempt_id,
            output_family_id=family_id,
        )
        request = RecordingMediaDeliveryRequest(
            media_id=str(media_asset_id),
            processing_attempt_id=attempt_id,
            output_family_id=family_id,
            purpose="governed_delivery",
            authorization_context=capability,
        )
        try:
            if member_reference is None:
                manifest = await service.deliver_entry_manifest(request)
                return LearnerReplayMediaDelivery(
                    body=manifest.body, content_type=manifest.content_type
                )
            member = await service.deliver_member(
                request, member_reference=str(member_reference)
            )
            return LearnerReplayMediaDelivery(
                body=member.body, content_type=member.content_type
            )
        except RecordingMediaDeliveryFailure:
            # Every refusal on the learner media path is a plain 404; the
            # media path leaks nothing about why (authority §9).
            return None

    return deliver_learner_replay_media


__all__ = [
    "LEARNER_REPLAY_MEMBER_URI_TEMPLATE",
    "LearnerReplayAudienceAuthorizer",
    "REASON_DELIVERY_STORAGE_UNCONFIGURED",
    "build_learner_replay_delivery_provider",
]
