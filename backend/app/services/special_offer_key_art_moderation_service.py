from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .special_offer_key_art_input_service import SpecialOfferKeyArtInput
from .special_offer_key_art_prompt_service import SpecialOfferKeyArtPromptBundle
from .special_offer_key_art_provider import SpecialOfferKeyArtProviderResult

MODERATION_PROVIDER = "fake_aveli_key_art_moderation"
MODERATION_PROVIDER_VERSION = "v1"


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtModerationResult:
    moderation_status: str
    reason_code: str | None
    moderation_provider: str | None = MODERATION_PROVIDER
    moderation_provider_version: str | None = MODERATION_PROVIDER_VERSION
    moderation_payload_hash: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def approved(self) -> bool:
        return self.moderation_status == "approved"


class FakeSpecialOfferKeyArtModerationService:
    def __init__(
        self,
        *,
        prompt_block_reason: str | None = None,
        image_status: str = "approved",
        image_reason_code: str | None = None,
        video_frame_status: str = "approved",
    ) -> None:
        from ..config import _is_cloud_runtime
        from .special_offers_service import SpecialOfferDomainError

        if _is_cloud_runtime():
            raise SpecialOfferDomainError(
                "fake_key_art_moderation_forbidden_in_production",
                status_code=503,
            )
        self.prompt_block_reason = prompt_block_reason
        self.image_status = image_status
        self.image_reason_code = image_reason_code
        self.video_frame_status = video_frame_status

    def check_prompt(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
    ) -> SpecialOfferKeyArtModerationResult | None:
        if self.prompt_block_reason:
            return SpecialOfferKeyArtModerationResult(
                moderation_status="blocked",
                reason_code=self.prompt_block_reason,
                moderation_payload_hash=_hash_moderation_payload(
                    "prompt",
                    key_art_input.source_art_input_hash,
                    prompt_bundle.template_hash,
                    self.prompt_block_reason,
                ),
                metadata={"stage": "prompt_safety"},
            )
        return None

    def moderate_image(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
        provider_result: SpecialOfferKeyArtProviderResult,
    ) -> SpecialOfferKeyArtModerationResult:
        status = str(self.image_status or "").strip().lower()
        if status not in {"approved", "rejected", "blocked", "error"}:
            status = "error"
        reason_code = self.image_reason_code
        if status != "approved" and not reason_code:
            reason_code = f"key_art_moderation_{status}"
        return SpecialOfferKeyArtModerationResult(
            moderation_status=status,
            reason_code=reason_code,
            moderation_payload_hash=_hash_moderation_payload(
                "image",
                key_art_input.source_art_input_hash,
                prompt_bundle.template_hash,
                provider_result.provider_generation_id,
                status,
                reason_code,
            ),
            metadata={
                "stage": "image_moderation",
                "fake_moderation": True,
                "provider_name": provider_result.provider_name,
                "provider_model": provider_result.provider_model,
                "provider_model_version": provider_result.provider_model_version,
                "provider_generation_id": provider_result.provider_generation_id,
                "provider_result_metadata": provider_result.metadata,
            },
        )


    def moderate_video_frames(
        self,
        *,
        frames: Sequence[bytes],
        subject_ref: str,
    ) -> SpecialOfferKeyArtModerationResult:
        """Moderate offer video frames locally using the image result format."""
        if not frames or not all(isinstance(frame, bytes) and frame for frame in frames):
            return _video_frames_result(
                "rejected",
                VIDEO_MODERATION_MISSING_FRAMES,
                frames=frames,
                subject_ref=subject_ref,
                metadata={"stage": "input", "fake_moderation": True},
            )
        status = str(self.video_frame_status or "").strip().lower()
        if status not in {"approved", "rejected", "error"}:
            status = "error"
        reason_code = {
            "approved": None,
            "rejected": VIDEO_MODERATION_REJECTED,
            "error": VIDEO_MODERATION_PROVIDER_ERROR,
        }[status]
        return _video_frames_result(
            status,
            reason_code,
            frames=frames,
            subject_ref=subject_ref,
            metadata={"stage": "video_frame_moderation", "fake_moderation": True},
        )


VIDEO_MODERATION_REJECTED = "special_offer_video_moderation_rejected"
VIDEO_MODERATION_PROVIDER_ERROR = "special_offer_video_moderation_provider_error"
VIDEO_MODERATION_MISSING_FRAMES = "special_offer_video_moderation_missing_frames"


def _video_frames_result(
    status: str,
    reason_code: str | None,
    *,
    frames: Sequence[bytes],
    subject_ref: str,
    moderation_provider: str | None = MODERATION_PROVIDER,
    moderation_provider_version: str | None = MODERATION_PROVIDER_VERSION,
    metadata: dict[str, Any] | None = None,
) -> SpecialOfferKeyArtModerationResult:
    frame_hashes = [
        hashlib.sha256(frame).hexdigest() if isinstance(frame, bytes) else ""
        for frame in frames or ()
    ]
    return SpecialOfferKeyArtModerationResult(
        moderation_status=status,
        reason_code=reason_code,
        moderation_provider=moderation_provider,
        moderation_provider_version=moderation_provider_version,
        moderation_payload_hash=_hash_moderation_payload(
            "video_frames", subject_ref, *frame_hashes, status, reason_code
        ),
        metadata={"sampled_frame_count": len(frame_hashes), **(metadata or {})},
    )


def _hash_moderation_payload(*values: Any) -> str:
    encoded = json.dumps(
        [str(value or "") for value in values],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class OpenAISpecialOfferKeyArtModerationService:

    OPENAI_MODERATIONS_URL = "https://api.openai.com/v1/moderations"
    OPENAI_MODERATION_MODEL = "omni-moderation-latest"

    moderation_provider = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: float = 30.0,
        transport: Any | None = None,
    ) -> None:
        normalized_key = str(api_key or "").strip()
        if not normalized_key:
            from .special_offers_service import SpecialOfferDomainError

            raise SpecialOfferDomainError(
                "key_art_moderation_missing_api_key",
                status_code=503,
            )
        self._api_key = normalized_key
        self._timeout_seconds = float(timeout_seconds)
        self._transport = transport

    def check_prompt(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
    ) -> SpecialOfferKeyArtModerationResult | None:
        # Evaluate the finished image learners will see.
        del key_art_input, prompt_bundle
        return None

    def moderate_image(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
        provider_result: SpecialOfferKeyArtProviderResult,
    ) -> SpecialOfferKeyArtModerationResult:
        import base64

        import httpx

        def _rejected(
            reason_code: str, metadata: dict[str, Any]
        ) -> SpecialOfferKeyArtModerationResult:
            return SpecialOfferKeyArtModerationResult(
                moderation_status="rejected",
                reason_code=reason_code,
                moderation_provider=self.moderation_provider,
                moderation_provider_version=self.OPENAI_MODERATION_MODEL,
                moderation_payload_hash=_hash_moderation_payload(
                    "image",
                    key_art_input.source_art_input_hash,
                    prompt_bundle.template_hash,
                    provider_result.provider_generation_id,
                    "rejected",
                    reason_code,
                ),
                metadata={
                    "endpoint": self.OPENAI_MODERATIONS_URL,
                    "fail_closed": True,
                    **metadata,
                },
            )

        image_bytes = provider_result.image_bytes
        if not isinstance(image_bytes, bytes) or not image_bytes:
            return _rejected(
                "key_art_moderation_missing_image_bytes",
                {"stage": "input"},
            )

        payload = {
            "model": self.OPENAI_MODERATION_MODEL,
            "input": [
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/jpeg;base64,"
                        + base64.b64encode(image_bytes).decode("ascii")
                    },
                }
            ],
        }
        try:
            client_kwargs: dict[str, Any] = {"timeout": self._timeout_seconds}
            if self._transport is not None:
                client_kwargs["transport"] = self._transport
            with httpx.Client(**client_kwargs) as client:
                response = client.post(
                    self.OPENAI_MODERATIONS_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
        except httpx.TimeoutException:
            return _rejected(
                "key_art_moderation_timeout_failed_closed",
                {"stage": "http_request"},
            )
        except httpx.HTTPError as exc:
            return _rejected(
                "key_art_moderation_network_failed_closed",
                {"stage": "http_request", "error_type": type(exc).__name__},
            )

        if response.status_code != 200:
            return _rejected(
                "key_art_moderation_http_error_failed_closed",
                {"stage": "http_response", "status_code": response.status_code},
            )

        try:
            body = response.json()
            result = body["results"][0]
            flagged = result["flagged"]
            if not isinstance(flagged, bool):
                raise TypeError("flagged is not a bool")
        except Exception as exc:
            return _rejected(
                "key_art_moderation_unexpected_response_failed_closed",
                {"stage": "response_parse", "error_type": type(exc).__name__},
            )

        status = "rejected" if flagged else "approved"
        reason_code = "openai_moderation_flagged" if flagged else None
        category_scores = result.get("category_scores")
        notable_categories = (
            {
                name: round(float(score), 4)
                for name, score in category_scores.items()
                if isinstance(score, (int, float)) and score >= 0.01
            }
            if isinstance(category_scores, dict)
            else None
        )
        return SpecialOfferKeyArtModerationResult(
            moderation_status=status,
            reason_code=reason_code,
            moderation_provider=self.moderation_provider,
            moderation_provider_version=str(
                body.get("model") or self.OPENAI_MODERATION_MODEL
            ),
            moderation_payload_hash=_hash_moderation_payload(
                "image",
                key_art_input.source_art_input_hash,
                prompt_bundle.template_hash,
                provider_result.provider_generation_id,
                status,
                reason_code,
            ),
            metadata={
                "endpoint": self.OPENAI_MODERATIONS_URL,
                "response_id": body.get("id"),
                "flagged": flagged,
                "notable_category_scores": notable_categories or {},
            },
        )


    def moderate_video_frames(
        self,
        *,
        frames: Sequence[bytes],
        subject_ref: str,
    ) -> SpecialOfferKeyArtModerationResult:
        """Apply the image moderation model to each sampled offer video frame."""
        import base64

        import httpx

        def _result(
            status: str, reason_code: str | None, metadata: dict[str, Any], version: str | None = None
        ) -> SpecialOfferKeyArtModerationResult:
            return _video_frames_result(
                status,
                reason_code,
                frames=frames,
                subject_ref=subject_ref,
                moderation_provider=self.moderation_provider,
                moderation_provider_version=version or self.OPENAI_MODERATION_MODEL,
                metadata={"endpoint": self.OPENAI_MODERATIONS_URL, **metadata},
            )

        if not frames or not all(isinstance(frame, bytes) and frame for frame in frames):
            return _result("rejected", VIDEO_MODERATION_MISSING_FRAMES, {"stage": "input", "fail_closed": True})

        model_version: str | None = None
        response_ids: list[Any] = []
        client_kwargs: dict[str, Any] = {"timeout": self._timeout_seconds}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        with httpx.Client(**client_kwargs) as client:
            for index, frame in enumerate(frames):
                payload = {
                    "model": self.OPENAI_MODERATION_MODEL,
                    "input": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/jpeg;base64,"
                                + base64.b64encode(frame).decode("ascii")
                            },
                        }
                    ],
                }
                try:
                    response = client.post(
                        self.OPENAI_MODERATIONS_URL,
                        json=payload,
                        headers={"Authorization": f"Bearer {self._api_key}"},
                    )
                except httpx.HTTPError as exc:
                    return _result(
                        "error",
                        VIDEO_MODERATION_PROVIDER_ERROR,
                        {"stage": "http_request", "frame_index": index, "error_type": type(exc).__name__},
                    )
                if response.status_code != 200:
                    return _result(
                        "error",
                        VIDEO_MODERATION_PROVIDER_ERROR,
                        {"stage": "http_response", "frame_index": index, "status_code": response.status_code},
                    )
                try:
                    body = response.json()
                    flagged = body["results"][0]["flagged"]
                    if not isinstance(flagged, bool):
                        raise TypeError("flagged is not a bool")
                except Exception as exc:
                    return _result(
                        "error",
                        VIDEO_MODERATION_PROVIDER_ERROR,
                        {"stage": "response_parse", "frame_index": index, "error_type": type(exc).__name__},
                    )
                model_version = str(body.get("model") or self.OPENAI_MODERATION_MODEL)
                response_ids.append(body.get("id"))
                if flagged:
                    return _result(
                        "rejected",
                        VIDEO_MODERATION_REJECTED,
                        {"stage": "video_frame_moderation", "frame_index": index, "flagged": True,
                         "response_ids": response_ids},
                        model_version,
                    )
        return _result(
            "approved",
            None,
            {"stage": "video_frame_moderation", "flagged": False, "response_ids": response_ids},
            model_version,
        )


def build_configured_special_offer_key_art_moderation_service() -> Any:
    """Use the real service in the cloud and the test implementation locally."""
    from ..config import _is_cloud_runtime, settings

    if _is_cloud_runtime():
        return OpenAISpecialOfferKeyArtModerationService(
            api_key=str(settings.openai_api_key or ""),
        )
    return FakeSpecialOfferKeyArtModerationService()


__all__ = [
    "FakeSpecialOfferKeyArtModerationService",
    "MODERATION_PROVIDER",
    "MODERATION_PROVIDER_VERSION",
    "OpenAISpecialOfferKeyArtModerationService",
    "SpecialOfferKeyArtModerationResult",
    "VIDEO_MODERATION_MISSING_FRAMES",
    "VIDEO_MODERATION_PROVIDER_ERROR",
    "VIDEO_MODERATION_REJECTED",
    "build_configured_special_offer_key_art_moderation_service",
]
