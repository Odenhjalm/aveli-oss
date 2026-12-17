from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
import base64
import hashlib
import json
import logging
from typing import Any, Mapping, Protocol, Sequence

import httpx

from ..config import settings
from .special_offer_key_art_input_service import SpecialOfferKeyArtInput
from .special_offer_key_art_prompt_service import SpecialOfferKeyArtPromptBundle
from .special_offers_service import SpecialOfferDomainError

FAKE_PROVIDER_NAME = "fake_aveli_key_art_provider"
FAKE_PROVIDER_MODEL = "fake_key_art_source_model"
FAKE_PROVIDER_MODEL_VERSION = "v1"
OPENAI_PROVIDER_NAME = "openai"
OPENAI_CAMPAIGN_WORKFLOW_TYPE = "reference_conditioned_campaign_composition"
OPENAI_CAMPAIGN_MODEL = "gpt-image-2.5-sunburst"
OPENAI_DEFAULT_MODEL = OPENAI_CAMPAIGN_MODEL
OPENAI_DEFAULT_SIZE = "1536x1024"
OPENAI_DEFAULT_QUALITY = "high"
OPENAI_PROVIDER_MODEL_VERSION = "image-api-v1"
OPENAI_IMAGES_URL = "https://api.openai.com/v1/images/generations"
OPENAI_IMAGE_EDITS_URL = "https://api.openai.com/v1/images/edits"
OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
OPENAI_CAMPAIGN_ENDPOINT = "/v1/images/edits"
OPENAI_CAMPAIGN_MAX_REFERENCE_COUNT = 16
OPENAI_CAMPAIGN_ACCEPTED_MIME_TYPES = (
    "image/jpeg",
    "image/png",
    "image/webp",
)
OPENAI_CAMPAIGN_REFERENCE_FIDELITY_PROFILE = "gpt-image-2.5-sunburst-default-high-fidelity"
OPENAI_CAPABILITY_PROBE_PROMPT = (
    "Render a simple still life photograph of a white ceramic mug on a wooden "
    "table in natural daylight."
)

logger = logging.getLogger(__name__)

_FALLBACK_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00"
    b"\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\x09\x09\x08\x0a\x0c\x14"
    b"\x0d\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a"
    b"\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342"
    b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
    b"\xff\xc4\x00\x14\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    b"\x00\x00\x00\x00\x00\x00\x00"
    b"\xff\xc4\x00\x14\x10\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    b"\x00\x00\x00\x00\x00\x00\x00"
    b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xd2\xcf \xff\xd9"
)

_CAPABILITY_PROBE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAHklEQVR42mO4ducW"
    "SYhhGGp48+YJGhrVMDxjmiACAPHQkt/1M80NAAAAAElFTkSuQmCC"
)


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtProviderCapability:
    workflow_type: str
    endpoint: str
    endpoint_url: str
    model: str
    supports_multiple_references: bool
    accepted_mime_types: tuple[str, ...]
    max_reference_count: int
    output_size: str
    output_quality: str
    output_format: str
    reference_fidelity_profile: str
    no_silent_fallback: bool
    moderation_required: bool

    def metadata(self) -> dict[str, Any]:
        return {
            "workflow_type": self.workflow_type,
            "endpoint": self.endpoint,
            "endpoint_url": self.endpoint_url,
            "model": self.model,
            "supports_multiple_references": self.supports_multiple_references,
            "accepted_mime_types": list(self.accepted_mime_types),
            "max_reference_count": self.max_reference_count,
            "output_size": self.output_size,
            "output_quality": self.output_quality,
            "output_format": self.output_format,
            "reference_fidelity_profile": self.reference_fidelity_profile,
            "no_silent_fallback": self.no_silent_fallback,
            "moderation_required": self.moderation_required,
        }


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtReferenceImage:
    reference_id: str
    course_id: str
    media_asset_id: str
    content_hash: str
    image_bytes: bytes
    mime_type: str = "image/jpeg"


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtProviderResult:
    image_bytes: bytes
    provider_name: str
    provider_model: str
    provider_model_version: str | None
    provider_generation_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


class SpecialOfferKeyArtProvider(Protocol):
    provider_name: str
    provider_model: str
    provider_model_version: str | None

    async def generate(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
        reference_images: Sequence[SpecialOfferKeyArtReferenceImage] = (),
    ) -> SpecialOfferKeyArtProviderResult:
        ...


class FakeSpecialOfferKeyArtProvider:
    provider_name = FAKE_PROVIDER_NAME
    provider_model = FAKE_PROVIDER_MODEL
    provider_model_version = FAKE_PROVIDER_MODEL_VERSION

    def __init__(self, *, fail: bool = False) -> None:
        from ..config import _is_cloud_runtime

        if _is_cloud_runtime():
            raise SpecialOfferDomainError(
                "fake_key_art_provider_forbidden_in_production",
                status_code=503,
            )
        self._fail = bool(fail)
        self.call_count = 0

    async def generate(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
        reference_images: Sequence[SpecialOfferKeyArtReferenceImage] = (),
    ) -> SpecialOfferKeyArtProviderResult:
        self.call_count += 1
        if self._fail:
            raise SpecialOfferDomainError(
                "provider_unavailable",
                status_code=503,
            )

        image_bytes = build_fake_key_art_bytes(
            input_hash=key_art_input.source_art_input_hash,
            prompt_template_hash=prompt_bundle.template_hash,
            reference_manifest_hash=_reference_manifest_hash(reference_images),
        )
        provider_generation_id = (
            "fake-key-art:"
            f"{key_art_input.source_art_input_hash[:16]}:"
            f"{prompt_bundle.template_hash[:16]}:"
            f"{_reference_manifest_hash(reference_images)[:16]}"
        )
        return SpecialOfferKeyArtProviderResult(
            image_bytes=image_bytes,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=provider_generation_id,
            metadata={
                "fake_provider": True,
                "source_art_input_hash": key_art_input.source_art_input_hash,
                "reference_count": len(reference_images),
                "reference_manifest_hash": _reference_manifest_hash(reference_images),
            },
        )


class OpenAISpecialOfferKeyArtProvider:
    provider_name = OPENAI_PROVIDER_NAME
    provider_model_version = OPENAI_PROVIDER_MODEL_VERSION

    def __init__(
        self,
        *,
        api_key: str,
        model: str = OPENAI_DEFAULT_MODEL,
        size: str = OPENAI_DEFAULT_SIZE,
        quality: str = OPENAI_DEFAULT_QUALITY,
        timeout_seconds: float = 120.0,
    ) -> None:
        normalized_api_key = str(api_key or "").strip()
        if not normalized_api_key:
            raise SpecialOfferDomainError("provider_unavailable", status_code=503)
        self._api_key = normalized_api_key
        self.provider_model = _normalize_nonblank(
            model,
            default=OPENAI_DEFAULT_MODEL,
        )
        self._size = _normalize_openai_size(size)
        self._quality = _normalize_openai_quality(quality)
        self._timeout_seconds = max(10.0, float(timeout_seconds or 120.0))
        self._campaign_edits_capability_verified = False

    @property
    def output_size(self) -> str:
        return self._size

    @property
    def output_quality(self) -> str:
        return self._quality

    def campaign_capability(self) -> SpecialOfferKeyArtProviderCapability:
        if self.provider_model != OPENAI_CAMPAIGN_MODEL:
            raise SpecialOfferDomainError(
                "campaign_model_unavailable",
                status_code=409,
                context={
                    "required_model": OPENAI_CAMPAIGN_MODEL,
                    "selected_model": self.provider_model,
                },
            )
        return SpecialOfferKeyArtProviderCapability(
            workflow_type=OPENAI_CAMPAIGN_WORKFLOW_TYPE,
            endpoint=OPENAI_CAMPAIGN_ENDPOINT,
            endpoint_url=OPENAI_IMAGE_EDITS_URL,
            model=OPENAI_CAMPAIGN_MODEL,
            supports_multiple_references=True,
            accepted_mime_types=OPENAI_CAMPAIGN_ACCEPTED_MIME_TYPES,
            max_reference_count=OPENAI_CAMPAIGN_MAX_REFERENCE_COUNT,
            output_size=self._size,
            output_quality=self._quality,
            output_format="jpeg",
            reference_fidelity_profile=OPENAI_CAMPAIGN_REFERENCE_FIDELITY_PROFILE,
            no_silent_fallback=True,
            moderation_required=True,
        )

    async def generate(
        self,
        *,
        key_art_input: SpecialOfferKeyArtInput,
        prompt_bundle: SpecialOfferKeyArtPromptBundle,
        reference_images: Sequence[SpecialOfferKeyArtReferenceImage] = (),
    ) -> SpecialOfferKeyArtProviderResult:
        prompt = _build_openai_source_art_prompt(
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
            reference_images=reference_images,
        )
        capability = self.campaign_capability()
        _validate_campaign_reference_images(reference_images, capability=capability)
        payload: dict[str, Any] = {
            "model": self.provider_model,
            "prompt": prompt,
            "n": 1,
            "size": self._size,
            "quality": self._quality,
            "output_format": "jpeg",
            "background": "opaque",
        }
        timeout = httpx.Timeout(
            self._timeout_seconds,
            connect=min(15.0, self._timeout_seconds),
            read=self._timeout_seconds,
            write=30.0,
            pool=10.0,
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                probe_metadata = await self._verify_campaign_edits_capability(
                    client,
                )
                response = await _post_openai_image_edit(
                    client,
                    api_key=self._api_key,
                    payload=payload,
                    reference_images=reference_images,
                )
            except httpx.HTTPError as exc:
                logger.warning(
                    "special_offer_openai_key_art_request_failed error_class=%s",
                    exc.__class__.__name__,
                )
                raise SpecialOfferDomainError(
                    "provider_unavailable",
                    status_code=503,
                ) from exc

        if response.status_code >= 400:
            logger.warning(
                "special_offer_openai_key_art_rejected status=%s error=%s",
                response.status_code,
                _safe_openai_error_code(response),
            )
            raise SpecialOfferDomainError(
                _openai_campaign_error_code(response),
                status_code=503 if response.status_code >= 500 else 502,
            )

        try:
            response_payload = response.json()
        except ValueError as exc:
            raise SpecialOfferDomainError(
                "key_art_generation_failed",
                status_code=502,
            ) from exc

        image_endpoint = "images.edits"
        image_bytes = _extract_openai_image_bytes(response_payload)
        content_hash = hashlib.sha256(image_bytes).hexdigest()
        response_identifier = response_payload.get("id") or response_payload.get("created")
        provider_generation_id = (
            f"openai-image:{response_identifier or 'unknown'}:{content_hash[:32]}"
        )
        metadata = _openai_result_metadata(
            response_payload,
            requested_size=self._size,
            requested_quality=self._quality,
            reference_images=reference_images,
            image_endpoint=image_endpoint,
            capability=capability,
            probe_metadata=probe_metadata,
        )
        return SpecialOfferKeyArtProviderResult(
            image_bytes=image_bytes,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=provider_generation_id,
            metadata=metadata,
        )

    async def _verify_campaign_edits_capability(
        self,
        client: httpx.AsyncClient,
    ) -> dict[str, Any]:
        if self._campaign_edits_capability_verified:
            return {"capability_probe": "cached"}

        payload = {
            "model": OPENAI_CAMPAIGN_MODEL,
            "prompt": OPENAI_CAPABILITY_PROBE_PROMPT,
            "n": "1",
            "size": self._size,
            "quality": self._quality,
            "output_format": "jpeg",
            "background": "opaque",
        }
        files = [
            (
                "image[]",
                (
                    "aveli-openai-capability-probe.png",
                    _CAPABILITY_PROBE_PNG,
                    "image/png",
                ),
            )
        ]
        response = await client.post(
            OPENAI_IMAGE_EDITS_URL,
            data=payload,
            files=files,
            headers={"Authorization": f"Bearer {self._api_key}"},
        )
        if response.status_code >= 400:
            failure = _openai_capability_probe_failure(response)
            logger.warning(
                (
                    "special_offer_openai_campaign_edits_probe_rejected "
                    "provider=%s endpoint=%s model=%s probe_result_category=%s "
                    "status=%s error=%s capability_outcome=failed"
                ),
                OPENAI_PROVIDER_NAME,
                OPENAI_CAMPAIGN_ENDPOINT,
                OPENAI_CAMPAIGN_MODEL,
                failure["probe_result_category"],
                response.status_code,
                failure["openai_error_code"],
            )
            raise SpecialOfferDomainError(
                str(failure["error_code"]),
                status_code=503 if response.status_code >= 500 else 409,
                context=failure,
            )
        self._campaign_edits_capability_verified = True
        try:
            response_payload = response.json()
        except ValueError:
            response_payload = {}
        logger.info(
            (
                "special_offer_openai_campaign_edits_probe_passed "
                "provider=%s endpoint=%s model=%s probe_result_category=%s "
                "status=%s capability_outcome=passed"
            ),
            OPENAI_PROVIDER_NAME,
            OPENAI_CAMPAIGN_ENDPOINT,
            OPENAI_CAMPAIGN_MODEL,
            "edits_capability_available",
            response.status_code,
        )
        return {
            "capability_probe": "passed",
            "capability_probe_outcome": "passed",
            "capability_probe_result_category": "edits_capability_available",
            "capability_probe_endpoint": "images.edits",
            "capability_probe_model": OPENAI_CAMPAIGN_MODEL,
            "capability_probe_media": "synthetic_non_aveli_png",
            "capability_probe_http_status": response.status_code,
            "capability_probe_response_id": _response_identifier(response_payload),
        }


def build_configured_special_offer_key_art_provider() -> SpecialOfferKeyArtProvider:
    provider = str(settings.special_offer_key_art_provider or "fake").strip().lower()
    if provider in {"fake", "fake_aveli_key_art_provider"}:
        return FakeSpecialOfferKeyArtProvider()
    if provider in {"gpt-image", "gpt-image-1"}:
        raise SpecialOfferDomainError(
            "campaign_provider_invalid_config",
            status_code=409,
        )
    if provider == "openai":
        api_key = str(settings.openai_api_key or "").strip()
        if not api_key:
            raise SpecialOfferDomainError("provider_unavailable", status_code=503)
        return OpenAISpecialOfferKeyArtProvider(
            api_key=api_key,
            model=settings.special_offer_key_art_openai_model,
            size=settings.special_offer_key_art_openai_size,
            quality=settings.special_offer_key_art_openai_quality,
            timeout_seconds=settings.special_offer_key_art_openai_timeout_seconds,
        )
    raise SpecialOfferDomainError(
        "campaign_provider_invalid_config",
        status_code=409,
    )


def build_fake_key_art_bytes(
    *,
    input_hash: str,
    prompt_template_hash: str,
    reference_manifest_hash: str | None = None,
) -> bytes:
    seed = hashlib.sha256(
        f"{input_hash}:{prompt_template_hash}:{reference_manifest_hash or ''}".encode()
    ).digest()
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        return _FALLBACK_JPEG + input_hash.encode("ascii", errors="ignore")

    width, height = 1600, 1000
    start = (186 + seed[0] % 36, 244, 247)
    mid = (216, 226 + seed[1] % 24, 255)
    end = (235, 212 + seed[2] % 28, 255)
    image = Image.new("RGB", (width, height), start)
    pixels = image.load()
    for y in range(height):
        ty = y / max(1, height - 1)
        for x in range(width):
            tx = x / max(1, width - 1)
            blend = (tx * 0.58) + (ty * 0.42)
            if blend < 0.5:
                local = blend / 0.5
                color = _mix_rgb(start, mid, local)
            else:
                local = (blend - 0.5) / 0.5
                color = _mix_rgb(mid, end, local)
            pixels[x, y] = color

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    draw.ellipse((510, 120, 1230, 840), fill=(255, 244, 224, 128))
    draw.ellipse((920, 60, 1680, 980), fill=(190, 235, 255, 96))
    draw.ellipse((-240, 170, 760, 1150), fill=(226, 202, 255, 82))
    for index in range(7):
        x0 = 120 + ((seed[index] * 37) % 1240)
        y0 = 90 + ((seed[index + 7] * 29) % 740)
        radius = 70 + (seed[index + 14] % 160)
        draw.ellipse(
            (x0 - radius, y0 - radius, x0 + radius, y0 + radius),
            fill=(255, 255, 255, 28 + (seed[index] % 36)),
        )
    overlay = overlay.filter(ImageFilter.GaussianBlur(46))
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")

    output = BytesIO()
    image.save(output, format="JPEG", quality=91, optimize=True)
    return output.getvalue()


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    clamped = max(0.0, min(1.0, t))
    return tuple(
        int(round(a[index] + ((b[index] - a[index]) * clamped)))
        for index in range(3)
    )


def _build_openai_source_art_prompt(
    *,
    key_art_input: SpecialOfferKeyArtInput,
    prompt_bundle: SpecialOfferKeyArtPromptBundle,
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage] = (),
) -> str:
    reference_manifest_text = _openai_reference_manifest_text(
        key_art_input=key_art_input,
        reference_images=reference_images,
    )
    return (
        f"{prompt_bundle.prompt_text}\n\n"
        f"{reference_manifest_text}"
        "Canonical source-art role: generate one fresh integrated cinematic campaign "
        "composition only. The source art must carry the emotional/cinematic "
        "experience, visual pacing, protagonist hierarchy, and symbolic worldbuilding; "
        "the backend will only add deterministic commerce finishing, logo, title, "
        "bullets, pricing, readability, metadata, and currentness after this source "
        "image is stored.\n\n"
        f"Negative constraints: {prompt_bundle.negative_prompt}\n"
        "Critical: do not render any readable text, numbers, prices, currency, brand marks, "
        "logos, UI panels, buttons, badges, watermarks, signatures, or checkout elements."
    )


async def _post_openai_image_edit(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    payload: Mapping[str, Any],
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage],
) -> httpx.Response:
    data = {
        key: str(value)
        for key, value in payload.items()
        if key != "n" and value is not None
    }
    data["n"] = str(payload.get("n") or 1)
    files = [
        (
            "image[]",
            (
                _reference_filename(reference),
                reference.image_bytes,
                _normalize_reference_mime_type(reference.mime_type),
            ),
        )
        for reference in reference_images
    ]
    return await client.post(
        OPENAI_IMAGE_EDITS_URL,
        data=data,
        files=files,
        headers={"Authorization": f"Bearer {api_key}"},
    )


async def _post_openai_responses_image_generation(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    model: str,
    prompt: str,
    size: str,
    quality: str,
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage],
) -> httpx.Response:
    content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
    for reference in reference_images:
        mime_type = _normalize_reference_mime_type(reference.mime_type)
        encoded = base64.b64encode(reference.image_bytes).decode("ascii")
        content.append(
            {
                "type": "input_image",
                "image_url": f"data:{mime_type};base64,{encoded}",
            }
        )
    tool: dict[str, Any] = {
        "type": "image_generation",
        "size": size,
        "quality": quality,
        "output_format": "jpeg",
        "background": "opaque",
    }
    if reference_images:
        tool["action"] = "edit"
    payload = {
        "model": model,
        "input": [{"role": "user", "content": content}],
        "tools": [tool],
        "tool_choice": {"type": "image_generation"},
    }
    return await client.post(
        OPENAI_RESPONSES_URL,
        json=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )


def _openai_reference_manifest_text(
    *,
    key_art_input: SpecialOfferKeyArtInput,
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage],
) -> str:
    manifest = key_art_input.payload.get("course_cover_reference_manifest")
    references = []
    if isinstance(manifest, dict):
        raw_references = manifest.get("references")
        if isinstance(raw_references, list):
            references = [item for item in raw_references if isinstance(item, dict)]
    if not reference_images and not references:
        return ""

    lines = [
        "Course-cover image references are attached to this request in backend "
        "manifest order. Treat them as governed visual references for integrated "
        "campaign composition, not as pasted thumbnails or UI panels."
    ]
    reference_hashes = {
        reference.reference_id: reference.content_hash
        for reference in reference_images
    }
    for item in references:
        reference_id = str(item.get("reference_id") or "").strip()
        course_id = str(item.get("course_id") or "").strip()
        group_position = str(item.get("group_position") or "").strip()
        content_hash = str(
            reference_hashes.get(reference_id) or item.get("content_hash") or ""
        ).strip()
        if not reference_id or not course_id:
            continue
        lines.append(
            "- "
            f"{reference_id}: course_id={course_id}; group_position={group_position}; "
            f"content_hash={content_hash[:16]}; integrate as world, motif, palette, "
            "material, prop, or protagonist cue."
        )
    return "\n".join(lines) + "\n\n"


def _reference_manifest_hash(
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage],
) -> str:
    payload = [
        {
            "reference_id": reference.reference_id,
            "course_id": reference.course_id,
            "media_asset_id": reference.media_asset_id,
            "content_hash": reference.content_hash,
            "mime_type": _normalize_reference_mime_type(reference.mime_type),
            "byte_hash": hashlib.sha256(reference.image_bytes).hexdigest(),
        }
        for reference in reference_images
    ]
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def campaign_reference_manifest_metadata(
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage],
) -> dict[str, Any]:
    references = [
        {
            "reference_id": reference.reference_id,
            "course_id": reference.course_id,
            "cover_media_asset_id": reference.media_asset_id,
            "content_hash": reference.content_hash,
            "downloaded_byte_hash": hashlib.sha256(reference.image_bytes).hexdigest(),
            "mime_type": _normalize_reference_mime_type(reference.mime_type),
            "role": "course_cover_visual_reference",
            "reference_fidelity_profile": OPENAI_CAMPAIGN_REFERENCE_FIDELITY_PROFILE,
        }
        for reference in reference_images
    ]
    return {
        "workflow_type": OPENAI_CAMPAIGN_WORKFLOW_TYPE,
        "ordering": "backend_reference_manifest_order",
        "reference_count": len(reference_images),
        "reference_fidelity_profile": OPENAI_CAMPAIGN_REFERENCE_FIDELITY_PROFILE,
        "campaign_reference_manifest_hash": _reference_manifest_hash(reference_images),
        "references": references,
    }


def _reference_filename(reference: SpecialOfferKeyArtReferenceImage) -> str:
    reference_id = "".join(
        char if char.isalnum() or char in {"-", "_"} else "-"
        for char in str(reference.reference_id or "reference").strip()
    ).strip("-_")
    extension = {
        "image/png": "png",
        "image/webp": "webp",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
    }.get(_normalize_reference_mime_type(reference.mime_type), "jpg")
    return f"{reference_id or 'reference'}.{extension}"


def _normalize_reference_mime_type(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"image/png", "image/webp", "image/jpeg", "image/jpg"}:
        return "image/jpeg" if normalized == "image/jpg" else normalized
    return "image/jpeg"


def _validate_campaign_reference_images(
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage],
    *,
    capability: SpecialOfferKeyArtProviderCapability,
) -> None:
    if not reference_images:
        raise SpecialOfferDomainError("campaign_reference_missing", status_code=409)
    if len(reference_images) > capability.max_reference_count:
        raise SpecialOfferDomainError(
            "campaign_reference_manifest_invalid",
            status_code=409,
            context={
                "max_reference_count": capability.max_reference_count,
                "actual_reference_count": len(reference_images),
            },
        )
    accepted = set(capability.accepted_mime_types)
    for reference in reference_images:
        mime_type = _normalize_reference_mime_type(reference.mime_type)
        if mime_type not in accepted:
            raise SpecialOfferDomainError(
                "campaign_reference_manifest_invalid",
                status_code=409,
                context={
                    "reference_id": reference.reference_id,
                    "mime_type": mime_type,
                },
            )


def _extract_openai_image_bytes(response_payload: dict[str, Any]) -> bytes:
    data = response_payload.get("data")
    if not isinstance(data, list) or not data:
        raise SpecialOfferDomainError("key_art_generation_failed", status_code=502)
    first = data[0]
    if not isinstance(first, dict):
        raise SpecialOfferDomainError("key_art_generation_failed", status_code=502)
    b64_json = str(first.get("b64_json") or "").strip()
    if not b64_json:
        raise SpecialOfferDomainError("key_art_generation_failed", status_code=502)
    try:
        raw_bytes = base64.b64decode(b64_json, validate=True)
    except (ValueError, TypeError) as exc:
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=502,
        ) from exc
    if not raw_bytes:
        raise SpecialOfferDomainError("key_art_generation_failed", status_code=502)
    return _ensure_jpeg_bytes(raw_bytes)


def _extract_openai_responses_image_bytes(response_payload: dict[str, Any]) -> bytes:
    output = response_payload.get("output")
    if not isinstance(output, list):
        raise SpecialOfferDomainError("key_art_generation_failed", status_code=502)
    for item in output:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "image_generation_call":
            continue
        b64_json = str(item.get("result") or "").strip()
        if not b64_json:
            continue
        try:
            raw_bytes = base64.b64decode(b64_json, validate=True)
        except (ValueError, TypeError) as exc:
            raise SpecialOfferDomainError(
                "key_art_generation_failed",
                status_code=502,
            ) from exc
        if not raw_bytes:
            continue
        return _ensure_jpeg_bytes(raw_bytes)
    raise SpecialOfferDomainError("key_art_generation_failed", status_code=502)


def _ensure_jpeg_bytes(image_bytes: bytes) -> bytes:
    if image_bytes.startswith(b"\xff\xd8"):
        return image_bytes
    try:
        from PIL import Image
    except ImportError as exc:
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=502,
        ) from exc
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            output = BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=94, optimize=True)
            return output.getvalue()
    except Exception as exc:
        raise SpecialOfferDomainError(
            "key_art_generation_failed",
            status_code=502,
        ) from exc


def _openai_result_metadata(
    response_payload: dict[str, Any],
    *,
    requested_size: str,
    requested_quality: str,
    reference_images: Sequence[SpecialOfferKeyArtReferenceImage] = (),
    image_endpoint: str | None = None,
    capability: SpecialOfferKeyArtProviderCapability | None = None,
    probe_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    usage = response_payload.get("usage") if isinstance(response_payload, dict) else None
    metadata: dict[str, Any] = {
        "provider": OPENAI_PROVIDER_NAME,
        "workflow_type": OPENAI_CAMPAIGN_WORKFLOW_TYPE,
        "image_endpoint": image_endpoint
        or ("images.edits" if reference_images else "images.generations"),
        "requested_size": requested_size,
        "requested_quality": requested_quality,
        "requested_output_format": "jpeg",
        "reference_count": len(reference_images),
    }
    if capability is not None:
        metadata["provider_capability"] = capability.metadata()
    if probe_metadata:
        metadata.update(probe_metadata)
    if reference_images:
        metadata["reference_manifest_hash"] = _reference_manifest_hash(reference_images)
        metadata["reference_manifest"] = campaign_reference_manifest_metadata(
            reference_images
        )
    if isinstance(usage, dict):
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, int):
                metadata[key] = value
    response_id = _response_identifier(response_payload)
    if response_id:
        metadata["provider_response_id"] = response_id
    response_model = str(response_payload.get("model") or "").strip()
    if response_model:
        metadata["provider_response_model"] = response_model
    return metadata


def _response_identifier(response_payload: Mapping[str, Any]) -> str | None:
    value = response_payload.get("id") or response_payload.get("created")
    normalized = str(value or "").strip()
    return normalized or None


def _openai_campaign_error_code(response: httpx.Response) -> str:
    if response.status_code >= 500:
        return "campaign_provider_failed"
    safe_error = str(_safe_openai_error_code(response) or "").lower()
    if "model" in safe_error:
        return "campaign_model_unavailable"
    if "moderation" in safe_error or "safety" in safe_error:
        return "campaign_openai_edits_moderation_blocked"
    if response.status_code in {401, 403} and (
        "auth" in safe_error
        or "api_key" in safe_error
        or "permission" in safe_error
        or "unauthorized" in safe_error
    ):
        return "campaign_openai_auth_failed"
    return "campaign_openai_edits_unavailable"


def _openai_capability_probe_failure(response: httpx.Response) -> dict[str, Any]:
    safe_error = str(_safe_openai_error_code(response) or "").strip().lower()
    status_code = int(response.status_code)
    error_code = "campaign_openai_edits_unavailable"
    category = "endpoint_unavailable"

    if status_code >= 500:
        error_code = "campaign_provider_failed"
        category = "provider_error"
    elif "model" in safe_error:
        error_code = "campaign_model_unavailable"
        category = "model_not_found"
    elif "moderation" in safe_error or "safety" in safe_error:
        error_code = "campaign_openai_edits_moderation_blocked"
        category = "moderation_blocked"
    elif status_code in {401, 403} and (
        "auth" in safe_error
        or "api_key" in safe_error
        or "permission" in safe_error
        or "unauthorized" in safe_error
    ):
        error_code = "campaign_openai_auth_failed"
        category = "auth_failed"
    elif status_code == 404 or "endpoint" in safe_error or "not_found" in safe_error:
        error_code = "campaign_openai_edits_unavailable"
        category = "endpoint_unavailable"

    return {
        "error_code": error_code,
        "probe_result_category": category,
        "http_status": status_code,
        "capability_outcome": "failed",
        "provider_selected": OPENAI_PROVIDER_NAME,
        "endpoint": OPENAI_CAMPAIGN_ENDPOINT,
        "model": OPENAI_CAMPAIGN_MODEL,
        "openai_error_code": safe_error or None,
    }


def _safe_openai_error_code(response: httpx.Response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, dict):
        for key in ("code", "type"):
            value = str(error.get(key) or "").strip()
            if value:
                return value
    return None


def _normalize_openai_size(value: str) -> str:
    normalized = str(value or "").strip()
    allowed = {"1024x1024", "1536x1024", "1024x1536", "auto"}
    if normalized in allowed:
        return normalized
    return OPENAI_DEFAULT_SIZE


def _normalize_openai_quality(value: str) -> str:
    normalized = str(value or "").strip().lower()
    allowed = {"low", "medium", "high", "xhigh", "max", "auto"}
    if normalized in allowed:
        return normalized
    return OPENAI_DEFAULT_QUALITY


def _uses_responses_image_generation_tool(model: str) -> bool:
    normalized = str(model or "").strip().lower()
    if not normalized:
        return False
    return not (
        normalized.startswith("gpt-image-")
        or normalized.startswith("dall-e-")
        or normalized.startswith("chatgpt-image-")
    )


def _normalize_nonblank(value: str, *, default: str) -> str:
    normalized = str(value or "").strip()
    return normalized or default


__all__ = [
    "FAKE_PROVIDER_MODEL",
    "FAKE_PROVIDER_MODEL_VERSION",
    "FAKE_PROVIDER_NAME",
    "OPENAI_CAMPAIGN_MODEL",
    "OPENAI_CAMPAIGN_WORKFLOW_TYPE",
    "OPENAI_CAMPAIGN_ENDPOINT",
    "OPENAI_CAMPAIGN_MAX_REFERENCE_COUNT",
    "OPENAI_IMAGE_EDITS_URL",
    "OPENAI_RESPONSES_URL",
    "OPENAI_PROVIDER_NAME",
    "FakeSpecialOfferKeyArtProvider",
    "OpenAISpecialOfferKeyArtProvider",
    "SpecialOfferKeyArtProvider",
    "SpecialOfferKeyArtProviderCapability",
    "SpecialOfferKeyArtReferenceImage",
    "SpecialOfferKeyArtProviderResult",
    "build_fake_key_art_bytes",
    "build_configured_special_offer_key_art_provider",
    "campaign_reference_manifest_metadata",
]
