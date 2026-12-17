from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

import httpx

from ..config import settings
from .special_offer_package_description_input_service import (
    SpecialOfferPackageDescriptionInput,
)
from .special_offer_product_summary_prompt_service import (
    MAX_PRODUCT_SUMMARY_CHARACTERS,
    SpecialOfferProductSummaryPromptBundle,
)
from .special_offers_service import SpecialOfferDomainError
from .education_package_copy_service import narrative_is_valid


FAKE_PRODUCT_SUMMARY_PROVIDER_NAME = "fake_aveli_product_summary_provider"
FAKE_PRODUCT_SUMMARY_PROVIDER_MODEL = "deterministic_swedish_product_summary_v1"
FAKE_PRODUCT_SUMMARY_PROVIDER_MODEL_VERSION = "v1.0"
OPENAI_PRODUCT_SUMMARY_PROVIDER_NAME = "openai"
OPENAI_PRODUCT_SUMMARY_PROVIDER_MODEL_VERSION = "responses-api-v1"
OPENAI_PRODUCT_SUMMARY_DEFAULT_MODEL = "gpt-6-astra"
OPENAI_PRODUCT_SUMMARY_ENDPOINT = "/v1/responses"
OPENAI_PRODUCT_SUMMARY_RESPONSE_FORMAT = "structured_product_summary_v1"

_OPENAI_URL = "https://api.openai.com/v1/responses"
_OPENAI_MAX_RETRIES = 1
_OPENAI_TRANSIENT_STATUSES = {429, 500, 503}
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_DISCOUNT_RE = re.compile(r"\b(25\s*%|rabatt|discount|kampanjpris)\b", re.I)
_BLOCKED_PHRASES = (
    "garanterat resultat",
    "garanterad",
    "botar",
    "mirakel",
    "guaranteed",
    "cure",
)


@dataclass(frozen=True, slots=True)
class SpecialOfferProductSummaryProviderResult:
    generated_text: str
    provider_name: str
    provider_model: str
    provider_model_version: str | None
    provider_generation_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


class SpecialOfferProductSummaryProvider(Protocol):
    provider_name: str
    provider_model: str
    provider_model_version: str | None

    async def generate(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferProductSummaryPromptBundle,
    ) -> SpecialOfferProductSummaryProviderResult:
        ...


class FakeSpecialOfferProductSummaryProvider:
    provider_name = FAKE_PRODUCT_SUMMARY_PROVIDER_NAME
    provider_model = FAKE_PRODUCT_SUMMARY_PROVIDER_MODEL
    provider_model_version = FAKE_PRODUCT_SUMMARY_PROVIDER_MODEL_VERSION

    def __init__(self, *, generated_text: str | None = None, fail: bool = False) -> None:
        self._generated_text = generated_text
        self._fail = bool(fail)
        self.call_count = 0

    async def generate(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferProductSummaryPromptBundle,
    ) -> SpecialOfferProductSummaryProviderResult:
        self.call_count += 1
        if self._fail:
            raise SpecialOfferDomainError(
                "product_summary_provider_unavailable",
                status_code=503,
            )
        generated_text = self._generated_text or build_fake_product_summary_text(
            package_input
        )
        normalized = normalize_product_summary_text(generated_text)
        validate_product_summary_text(normalized)
        if not narrative_is_valid(normalized, package_input.payload.get("education_facts") or {}):
            raise SpecialOfferDomainError("education_package_copy_conflict", status_code=409)
        prompt_text_hash = hashlib.sha256(
            prompt_bundle.prompt_text.encode("utf-8")
        ).hexdigest()
        provider_generation_id = (
            "fake-product-summary:"
            f"{self.provider_model_version}:"
            f"{package_input.input_hash[:16]}:"
            f"{prompt_text_hash[:16]}"
        )
        return SpecialOfferProductSummaryProviderResult(
            generated_text=normalized,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=provider_generation_id,
            metadata={
                "fake_provider": True,
                "input_hash": package_input.input_hash,
                "prompt_template_hash": prompt_bundle.template_hash,
                "prompt_text_hash": prompt_text_hash,
                "max_length": MAX_PRODUCT_SUMMARY_CHARACTERS,
            },
        )


class OpenAIProductSummaryProvider:
    provider_name = OPENAI_PRODUCT_SUMMARY_PROVIDER_NAME
    provider_model_version = OPENAI_PRODUCT_SUMMARY_PROVIDER_MODEL_VERSION

    def __init__(
        self,
        *,
        api_key: str,
        model: str = OPENAI_PRODUCT_SUMMARY_DEFAULT_MODEL,
        timeout_seconds: float = 60.0,
    ) -> None:
        normalized_api_key = str(api_key or "").strip()
        if not normalized_api_key:
            raise SpecialOfferDomainError(
                "product_summary_openai_api_key_required",
                status_code=503,
            )
        self._api_key = normalized_api_key
        self.provider_model = _safe_line(model) or OPENAI_PRODUCT_SUMMARY_DEFAULT_MODEL
        self._timeout_seconds = max(float(timeout_seconds or 60.0), 1.0)

    async def generate(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferProductSummaryPromptBundle,
    ) -> SpecialOfferProductSummaryProviderResult:
        prompt_text_hash = hashlib.sha256(
            prompt_bundle.prompt_text.encode("utf-8")
        ).hexdigest()
        started = time.perf_counter()
        payload = _build_openai_payload(
            model=self.provider_model,
            prompt_text=prompt_bundle.prompt_text,
        )
        response_payload = await self._send(payload)
        duration_ms = int((time.perf_counter() - started) * 1000)
        generated_text = _extract_openai_product_summary(response_payload)
        if not narrative_is_valid(generated_text, package_input.payload.get("education_facts") or {}):
            raise SpecialOfferDomainError("education_package_copy_conflict", status_code=409)
        generated_text_hash = hash_product_summary_text(generated_text)
        response_id = _safe_line(response_payload.get("id")) or "unknown"
        return SpecialOfferProductSummaryProviderResult(
            generated_text=generated_text,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=(
                "openai-product-summary:"
                f"{response_id}:"
                f"{generated_text_hash[:32]}"
            ),
            metadata={
                "provider": self.provider_name,
                "endpoint": OPENAI_PRODUCT_SUMMARY_ENDPOINT,
                "model_requested": self.provider_model,
                "provider_response_id": response_id,
                "provider_response_model": _safe_line(response_payload.get("model")),
                "status": _safe_line(response_payload.get("status")),
                "generation_duration_ms": duration_ms,
                "response_format": OPENAI_PRODUCT_SUMMARY_RESPONSE_FORMAT,
                "prompt_template_hash": prompt_bundle.template_hash,
                "prompt_text_hash": prompt_text_hash,
                "input_hash": package_input.input_hash,
                "max_length": MAX_PRODUCT_SUMMARY_CHARACTERS,
            },
        )

    async def _send(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        timeout = httpx.Timeout(
            self._timeout_seconds,
            connect=min(10.0, self._timeout_seconds),
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            response: httpx.Response | None = None
            for attempt in range(_OPENAI_MAX_RETRIES + 1):
                try:
                    response = await client.post(
                        _OPENAI_URL,
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                except (httpx.TimeoutException, httpx.HTTPError) as exc:
                    if attempt < _OPENAI_MAX_RETRIES:
                        await asyncio.sleep(0.4 * (attempt + 1))
                        continue
                    raise SpecialOfferDomainError(
                        "product_summary_provider_unavailable",
                        status_code=503,
                    ) from exc
                if (
                    response.status_code in _OPENAI_TRANSIENT_STATUSES
                    and attempt < _OPENAI_MAX_RETRIES
                ):
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                break
        if response is None:
            raise SpecialOfferDomainError(
                "product_summary_provider_unavailable",
                status_code=503,
            )
        if response.status_code >= 400:
            raise SpecialOfferDomainError(
                "product_summary_provider_unavailable",
                status_code=502 if response.status_code >= 500 else 400,
            )
        try:
            parsed = response.json()
        except ValueError as exc:
            raise SpecialOfferDomainError(
                "product_summary_openai_malformed_response",
                status_code=502,
            ) from exc
        if not isinstance(parsed, Mapping):
            raise SpecialOfferDomainError(
                "product_summary_openai_malformed_response",
                status_code=502,
            )
        return parsed


def build_configured_special_offer_product_summary_provider() -> (
    SpecialOfferProductSummaryProvider
):
    provider = (
        str(getattr(settings, "special_offer_package_description_provider", "fake"))
        .strip()
        .lower()
    )
    if provider == "fake":
        return FakeSpecialOfferProductSummaryProvider()
    if provider == "openai":
        api_key = str(getattr(settings, "openai_api_key", "") or "").strip()
        if not api_key:
            raise SpecialOfferDomainError(
                "product_summary_openai_api_key_required",
                status_code=503,
            )
        return OpenAIProductSummaryProvider(
            api_key=api_key,
            model=getattr(
                settings,
                "special_offer_package_description_openai_model",
                OPENAI_PRODUCT_SUMMARY_DEFAULT_MODEL,
            ),
            timeout_seconds=float(
                getattr(
                    settings,
                    "special_offer_package_description_openai_timeout_seconds",
                    60.0,
                )
            ),
        )
    raise SpecialOfferDomainError(
        "product_summary_provider_invalid_config",
        status_code=503,
    )


def build_fake_product_summary_text(
    package_input: SpecialOfferPackageDescriptionInput,
) -> str:
    payload = package_input.payload
    product = _mapping(payload.get("product"))
    courses = [_mapping(course) for course in _sequence(payload.get("selected_courses"))]
    title = _safe_line(product.get("title")) or "Aveli-paketet"
    tagline = _safe_line(product.get("tagline"))
    course_titles = [_safe_line(course.get("title")) for course in courses]
    course_titles = [course_title for course_title in course_titles if course_title]
    course_count = len(course_titles)
    first_course = course_titles[0] if course_titles else "första steget"
    tagline_clause = f" med {tagline.lower()} som riktning" if tagline else ""
    return (
        f"{title} samlar {course_count} premiumkurser till en tydlig fortsättning "
        f"från {first_course}{tagline_clause}. En varm, strukturerad väg för dig "
        "som vill fördjupa praktiken och låta hela kursresan bära samma röda tråd."
    )


def normalize_product_summary_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def validate_product_summary_text(text: str) -> None:
    normalized = normalize_product_summary_text(text)
    if not normalized:
        raise SpecialOfferDomainError(
            "product_summary_empty",
            status_code=502,
        )
    if len(normalized) > MAX_PRODUCT_SUMMARY_CHARACTERS:
        raise SpecialOfferDomainError(
            "product_summary_too_long",
            status_code=502,
        )
    if _CONTROL_CHAR_RE.search(str(text or "")):
        raise SpecialOfferDomainError(
            "product_summary_control_characters",
            status_code=502,
        )
    if _HTML_TAG_RE.search(normalized):
        raise SpecialOfferDomainError(
            "product_summary_html_not_allowed",
            status_code=502,
        )
    lowered = normalized.lower()
    if _DISCOUNT_RE.search(normalized) or any(
        phrase in lowered for phrase in _BLOCKED_PHRASES
    ):
        raise SpecialOfferDomainError(
            "product_summary_unsupported_claim",
            status_code=502,
        )


def hash_product_summary_text(text: str) -> str:
    normalized = normalize_product_summary_text(text)
    validate_product_summary_text(normalized)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _build_openai_payload(*, model: str, prompt_text: str) -> dict[str, Any]:
    return {
        "model": model,
        "instructions": (
            "Svara endast med giltig JSON enligt schemat. "
            "product_summary ska vara svensk ren text utan Markdown eller HTML, "
            f"högst {MAX_PRODUCT_SUMMARY_CHARACTERS} tecken."
        ),
        "input": prompt_text,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "special_offer_product_summary",
                "strict": True,
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "product_summary": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": MAX_PRODUCT_SUMMARY_CHARACTERS,
                        }
                    },
                    "required": ["product_summary"],
                },
            }
        },
    }


def _extract_openai_product_summary(payload: Mapping[str, Any]) -> str:
    output_text = _safe_line(payload.get("output_text"))
    if output_text:
        return _parse_summary_json(output_text)
    for item in _sequence(payload.get("output")):
        for content in _sequence(_mapping(item).get("content")):
            text = _safe_line(_mapping(content).get("text"))
            if text:
                return _parse_summary_json(text)
    raise SpecialOfferDomainError(
        "product_summary_openai_missing_output",
        status_code=502,
    )


def _parse_summary_json(text: str) -> str:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecialOfferDomainError(
            "product_summary_openai_malformed_response",
            status_code=502,
        ) from exc
    if not isinstance(parsed, Mapping):
        raise SpecialOfferDomainError(
            "product_summary_openai_malformed_response",
            status_code=502,
        )
    summary = normalize_product_summary_text(parsed.get("product_summary"))
    validate_product_summary_text(summary)
    return summary


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _safe_line(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


__all__ = [
    "FAKE_PRODUCT_SUMMARY_PROVIDER_NAME",
    "MAX_PRODUCT_SUMMARY_CHARACTERS",
    "OPENAI_PRODUCT_SUMMARY_PROVIDER_NAME",
    "SpecialOfferProductSummaryProvider",
    "SpecialOfferProductSummaryProviderResult",
    "FakeSpecialOfferProductSummaryProvider",
    "OpenAIProductSummaryProvider",
    "build_configured_special_offer_product_summary_provider",
    "build_fake_product_summary_text",
    "hash_product_summary_text",
    "normalize_product_summary_text",
    "validate_product_summary_text",
]
