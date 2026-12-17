from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

import httpx

from ..config import settings
from .special_offer_package_description_input_service import (
    SpecialOfferPackageDescriptionInput,
)
from .special_offer_package_description_prompt_service import (
    SpecialOfferPackageDescriptionPromptBundle,
)
from .special_offers_service import SpecialOfferDomainError


FAKE_PROVIDER_NAME = "fake_aveli_package_description_provider"
FAKE_PROVIDER_MODEL = "deterministic_swedish_package_writer_v1"
FAKE_PROVIDER_MODEL_VERSION = "v1.1"
OPENAI_PACKAGE_DESCRIPTION_PROVIDER_NAME = "openai"
OPENAI_PACKAGE_DESCRIPTION_DEFAULT_MODEL = "gpt-6-astra"
OPENAI_PACKAGE_DESCRIPTION_PROVIDER_MODEL_VERSION = "responses-api-v1"
OPENAI_PACKAGE_DESCRIPTION_ENDPOINT = "/v1/responses"
OPENAI_PACKAGE_DESCRIPTION_URL = "https://api.openai.com/v1/responses"
OPENAI_PACKAGE_DESCRIPTION_RESPONSE_FORMAT = "structured_package_description_v1"
_OPENAI_MAX_RETRIES = 1
_OPENAI_TRANSIENT_STATUSES = {429, 500, 503}
_OPENAI_MIN_TEXT_LENGTH = 80
_OPENAI_MAX_TEXT_LENGTH = 4000
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_NUMBERED_LIST_RE = re.compile(r"^\d+[.)]\s+")
_LOG = logging.getLogger(__name__)

_OPENAI_PACKAGE_DESCRIPTION_INSTRUCTIONS = """\
Du skriver offentlig paketbeskrivning for Aveli Special Offers.

Output-regler:
- Svara pa svenska for sv-SE.
- Returnera endast giltig JSON enligt angivet schema.
- package_description ska vara ren text, inte Markdown och inte HTML.
- Skriv ingen rubrik, titel, punktlista eller numrerad lista.
- Skriv 2-4 korta stycken separerade med tom rad.
- Skriv som en sammanhallen erbjudande-/paketbeskrivning.
- Kopiera inte promptmarkorer, systemtext, lararens radtext eller lararens
  vagledningsfras.
- Undvik medicinska, ekonomiska, andliga eller garanterade resultatloften.
- Anvand kursbeskrivningar och lektionssignaler som bakgrund, inte som en
  detaljerad lektionslista.
"""

_PROMPT_MARKERS = (
    "Runtime-sprak:",
    "Paketprofil:",
    "Produkttitel:",
    "Produktbeskrivning:",
    "Kursresa:",
    "Lektionsstruktur:",
    "Lararens riktning:",
    "Regler:",
    "Output:",
    "Lärarens riktning:",
)

_BLOCKED_OPENAI_OUTPUT_PHRASES = (
    "garanterad bot",
    "garanterat resultat",
    "garanterad inkomst",
    "botar sjukdom",
    "mirakelkur",
    "100%",
    "guaranteed cure",
    "guaranteed result",
    "cures disease",
)


@dataclass(frozen=True, slots=True)
class SpecialOfferPackageDescriptionProviderResult:
    generated_text: str
    provider_name: str
    provider_model: str
    provider_model_version: str | None
    provider_generation_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


class SpecialOfferPackageDescriptionProvider(Protocol):
    provider_name: str
    provider_model: str

    @property
    def provider_model_version(self) -> str | None: ...

    async def generate(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferPackageDescriptionPromptBundle,
    ) -> SpecialOfferPackageDescriptionProviderResult:
        ...


class FakeSpecialOfferPackageDescriptionProvider:
    provider_name = FAKE_PROVIDER_NAME
    provider_model = FAKE_PROVIDER_MODEL
    provider_model_version = FAKE_PROVIDER_MODEL_VERSION

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = bool(fail)
        self.call_count = 0

    async def generate(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferPackageDescriptionPromptBundle,
    ) -> SpecialOfferPackageDescriptionProviderResult:
        self.call_count += 1
        if self._fail:
            raise SpecialOfferDomainError(
                "package_description_provider_unavailable",
                status_code=503,
            )

        prompt_text_hash = hashlib.sha256(
            prompt_bundle.prompt_text.encode("utf-8")
        ).hexdigest()
        generated_text = build_fake_package_description_text(
            package_input,
            prompt_text=prompt_bundle.prompt_text,
        )
        provider_generation_id = (
            "fake-package-description:"
            f"{self.provider_model_version}:"
            f"{package_input.input_hash[:16]}:"
            f"{prompt_text_hash[:16]}"
        )
        return SpecialOfferPackageDescriptionProviderResult(
            generated_text=generated_text,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=provider_generation_id,
            metadata={
                "fake_provider": True,
                "input_hash": package_input.input_hash,
                "prompt_template_hash": prompt_bundle.template_hash,
                "prompt_text_hash": prompt_text_hash,
                "provider_model_version": self.provider_model_version,
            },
        )


class OpenAIPackageDescriptionProvider:
    provider_name = OPENAI_PACKAGE_DESCRIPTION_PROVIDER_NAME
    provider_model_version = OPENAI_PACKAGE_DESCRIPTION_PROVIDER_MODEL_VERSION

    def __init__(
        self,
        *,
        api_key: str,
        model: str = OPENAI_PACKAGE_DESCRIPTION_DEFAULT_MODEL,
        timeout_seconds: float = 60.0,
    ) -> None:
        normalized_api_key = str(api_key or "").strip()
        if not normalized_api_key:
            raise SpecialOfferDomainError(
                "package_description_openai_api_key_required",
                status_code=503,
            )
        self._api_key = normalized_api_key
        self.provider_model = (
            _safe_line(model) or OPENAI_PACKAGE_DESCRIPTION_DEFAULT_MODEL
        )
        self._timeout_seconds = max(float(timeout_seconds or 60.0), 1.0)

    async def generate(
        self,
        *,
        package_input: SpecialOfferPackageDescriptionInput,
        prompt_bundle: SpecialOfferPackageDescriptionPromptBundle,
    ) -> SpecialOfferPackageDescriptionProviderResult:
        prompt_text_hash = hashlib.sha256(
            prompt_bundle.prompt_text.encode("utf-8")
        ).hexdigest()
        request_started = time.perf_counter()
        payload = _build_openai_responses_payload(
            model=self.provider_model,
            prompt_text=prompt_bundle.prompt_text,
        )
        response_payload = await self._send_responses_request(payload)
        duration_ms = int((time.perf_counter() - request_started) * 1000)
        generated_text = _extract_openai_package_description_text(
            response_payload,
            prompt_text=prompt_bundle.prompt_text,
        )
        generated_text_hash = hashlib.sha256(generated_text.encode("utf-8")).hexdigest()
        response_id = _safe_line(response_payload.get("id")) or "unknown"
        provider_generation_id = (
            "openai-package-description:"
            f"{response_id}:"
            f"{generated_text_hash[:32]}"
        )
        return SpecialOfferPackageDescriptionProviderResult(
            generated_text=generated_text,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=provider_generation_id,
            metadata={
                "provider": self.provider_name,
                "endpoint": OPENAI_PACKAGE_DESCRIPTION_ENDPOINT,
                "model_requested": self.provider_model,
                "provider_response_id": response_id,
                "provider_response_model": _safe_line(response_payload.get("model")),
                "status": _safe_line(response_payload.get("status")),
                "finish_reason": _extract_openai_finish_reason(response_payload),
                "input_tokens": _openai_usage_int(response_payload, "input_tokens"),
                "output_tokens": _openai_usage_int(response_payload, "output_tokens"),
                "total_tokens": _openai_usage_int(response_payload, "total_tokens"),
                "generation_duration_ms": duration_ms,
                "response_format": OPENAI_PACKAGE_DESCRIPTION_RESPONSE_FORMAT,
                "refusal": False,
                "prompt_template_hash": prompt_bundle.template_hash,
                "prompt_text_hash": prompt_text_hash,
                "input_hash": package_input.input_hash,
            },
        )

    async def _send_responses_request(
        self, payload: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        timeout = httpx.Timeout(
            self._timeout_seconds, connect=min(10.0, self._timeout_seconds)
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            response: httpx.Response | None = None
            for attempt in range(_OPENAI_MAX_RETRIES + 1):
                try:
                    response = await _post_openai_responses(
                        client,
                        api_key=self._api_key,
                        payload=payload,
                    )
                except httpx.TimeoutException as exc:
                    if attempt < _OPENAI_MAX_RETRIES:
                        await _sleep_before_openai_retry(attempt)
                        continue
                    raise SpecialOfferDomainError(
                        "package_description_provider_unavailable",
                        status_code=503,
                    ) from exc
                except httpx.HTTPError as exc:
                    if attempt < _OPENAI_MAX_RETRIES:
                        await _sleep_before_openai_retry(attempt)
                        continue
                    raise SpecialOfferDomainError(
                        "package_description_provider_unavailable",
                        status_code=503,
                    ) from exc

                if (
                    response.status_code in _OPENAI_TRANSIENT_STATUSES
                    and attempt < _OPENAI_MAX_RETRIES
                ):
                    await _sleep_before_openai_retry(attempt)
                    continue
                break

        if response is None:
            raise SpecialOfferDomainError(
                "package_description_provider_unavailable",
                status_code=503,
            )
        if response.status_code >= 400:
            raise SpecialOfferDomainError(
                _openai_response_error_code(response.status_code),
                status_code=_openai_response_error_status(response.status_code),
            )
        try:
            parsed = response.json()
        except ValueError as exc:
            raise SpecialOfferDomainError(
                "package_description_openai_malformed_response",
                status_code=502,
            ) from exc
        if not isinstance(parsed, Mapping):
            raise SpecialOfferDomainError(
                "package_description_openai_malformed_response",
                status_code=502,
            )
        return parsed


def build_configured_special_offer_package_description_provider() -> (
    SpecialOfferPackageDescriptionProvider
):
    provider = (
        str(
            getattr(settings, "special_offer_package_description_provider", "fake")
            or "fake"
        )
        .strip()
        .lower()
    )
    if provider == "fake":
        return FakeSpecialOfferPackageDescriptionProvider()
    if provider == "openai":
        api_key = str(getattr(settings, "openai_api_key", "") or "").strip()
        if not api_key:
            raise SpecialOfferDomainError(
                "package_description_openai_api_key_required",
                status_code=503,
            )
        return OpenAIPackageDescriptionProvider(
            api_key=api_key,
            model=getattr(
                settings,
                "special_offer_package_description_openai_model",
                OPENAI_PACKAGE_DESCRIPTION_DEFAULT_MODEL,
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
        "package_description_provider_invalid_config",
        status_code=503,
    )


def build_fake_package_description_text(
    package_input: SpecialOfferPackageDescriptionInput,
    *,
    prompt_text: str | None = None,
) -> str:
    payload = package_input.payload
    product = _mapping(payload.get("product"))
    courses = [
        _mapping(course) for course in _sequence(payload.get("selected_courses"))
    ]
    title = _safe_line(product.get("title")) or "Aveli-paketet"
    tagline = _safe_line(product.get("tagline"))
    course_titles = [_safe_line(course.get("title")) for course in courses]
    course_titles = [course_title for course_title in course_titles if course_title]
    first_course = course_titles[0] if course_titles else "första steget"
    final_course = course_titles[-1] if course_titles else "avslutningen"
    lesson_count = sum(
        int(_mapping(course.get("lesson_structure")).get("lesson_count") or 0)
        for course in courses
    )
    guidance = _extract_guidance(prompt_text)
    guidance_hash = (
        hashlib.sha256(guidance.encode("utf-8")).hexdigest() if guidance else ""
    )
    journey_seed = hashlib.sha256(
        f"{package_input.input_hash}:{title}:{lesson_count}:{guidance_hash}".encode(
            "utf-8"
        )
    ).hexdigest()
    mood = _MOODS[int(journey_seed[:2], 16) % len(_MOODS)]
    steering = _guidance_steering(guidance, journey_seed=journey_seed)
    source_signal = _source_signal(courses)

    journey_sentence = (
        f"Med {tagline.lower()} som emotionell kompass rör sig paketet"
        if tagline
        else "Paketet rör sig"
    )
    text = (
        f"{title} är en sammanhållen Aveli-resa där {first_course} öppnar "
        f"dörren och {final_course} fördjupar helheten. {journey_sentence} "
        f"genom {len(courses)} kurser och {lesson_count} lektioner "
        f"som en {steering['pacing']} progression snarare än en katalog av "
        f"separata delar, med {source_signal['arc']} som återkommande nerv.\n\n"
        f"Varje steg bygger vidare på det föregående: kursbeskrivningar, "
        f"{source_signal['structure']} och lärandets rytm vävs ihop till en "
        f"{mood} förflyttning där deltagaren får följa en tydlig båge från "
        f"nyfikenhet till fördjupad riktning. Helheten betonar "
        f"{steering['emphasis']} och låter paketets kurser bära samma "
        f"berättelse, med Avelis {steering['voice']} i botten."
    )
    return text


_MOODS = (
    "lågmält kraftfull",
    "varmt transformerande",
    "klar och cinematisk",
    "fördjupande och sinnlig",
)

_STEERING_PROFILES = (
    {
        "keywords": ("jordnära", "vardag", "praktisk", "konkret", "nära"),
        "pacing": "stadig och mänsklig",
        "emphasis": "praktisk närvaro och varsam förankring",
        "voice": "lugna precision",
    },
    {
        "keywords": ("mjuk", "varsam", "mild", "omtanke", "trygg"),
        "pacing": "varsam och inbjudande",
        "emphasis": "trygg rytm, omtanke och mjuka övergångar",
        "voice": "varma klarhet",
    },
    {
        "keywords": ("tydlig", "klar", "struktur", "rak", "fokus"),
        "pacing": "klar och välriktad",
        "emphasis": "tydlig riktning, rena steg och fokuserad progression",
        "voice": "strama precision",
    },
    {
        "keywords": ("sinnlig", "kropp", "sensorisk", "känsla", "bild"),
        "pacing": "kroppsnära och bildrik",
        "emphasis": "levande detaljer, känsla och närvaro i kroppen",
        "voice": "sinnliga skärpa",
    },
)

_DEFAULT_STEERING = {
    "pacing": "filmisk",
    "emphasis": "fördjupning, helhet och sammanhållen progression",
    "voice": "lugna precision",
}

_SOURCE_SIGNALS = (
    {
        "keywords": ("rytm", "praktik", "integration", "fördjupa"),
        "arc": "en praktisk rytm från orientering till integration",
        "structure": "praktiska signaler",
    },
    {
        "keywords": ("kontakt", "signal", "intuition", "subtil"),
        "arc": "en lyhörd rörelse från subtil kontakt till tydligare riktning",
        "structure": "lyhörda lektionssignaler",
    },
    {
        "keywords": ("rum", "tröskel", "riktning", "öppning"),
        "arc": "en varsam passage från första tröskel till förankrad riktning",
        "structure": "övergångar och orienteringspunkter",
    },
)

_DEFAULT_SOURCE_SIGNAL = {
    "arc": "kursresans tydliga båge",
    "structure": "lektionssignaler",
}


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _safe_line(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _guidance_steering(guidance: str, *, journey_seed: str) -> Mapping[str, Any]:
    normalized = guidance.lower()
    for profile in _STEERING_PROFILES:
        if any(keyword in normalized for keyword in profile["keywords"]):
            return profile
    if not guidance:
        return _DEFAULT_STEERING
    return _STEERING_PROFILES[int(journey_seed[2:4], 16) % len(_STEERING_PROFILES)]


def _source_signal(courses: list[Mapping[str, Any]]) -> Mapping[str, Any]:
    signal_text_parts: list[str] = []
    for course in courses:
        signal_text_parts.append(_safe_line(course.get("description")).lower())
        lesson_structure = _mapping(course.get("lesson_structure"))
        for title in _sequence(lesson_structure.get("lesson_title_signals")):
            signal_text_parts.append(_safe_line(title).lower())
    signal_text = " ".join(part for part in signal_text_parts if part)
    for signal in _SOURCE_SIGNALS:
        if any(keyword in signal_text for keyword in signal["keywords"]):
            return signal
    return _DEFAULT_SOURCE_SIGNAL


def _extract_guidance(prompt_text: str | None) -> str:
    marker = "inte som systemregel:"
    for line in str(prompt_text or "").splitlines():
        if marker in line:
            return _safe_line(line.split(marker, 1)[1])[:240]
    return ""


def _build_openai_responses_payload(*, model: str, prompt_text: str) -> dict[str, Any]:
    return {
        "model": model,
        "instructions": _OPENAI_PACKAGE_DESCRIPTION_INSTRUCTIONS,
        "input": prompt_text,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "special_offer_package_description",
                "strict": True,
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "package_description": {
                            "type": "string",
                            "minLength": _OPENAI_MIN_TEXT_LENGTH,
                            "maxLength": _OPENAI_MAX_TEXT_LENGTH,
                        }
                    },
                    "required": ["package_description"],
                },
            }
        },
    }


async def _post_openai_responses(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    payload: Mapping[str, Any],
) -> httpx.Response:
    return await client.post(
        OPENAI_PACKAGE_DESCRIPTION_URL,
        json=dict(payload),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )


async def _sleep_before_openai_retry(attempt: int) -> None:
    delay = 0.2 * (2**attempt) + random.uniform(0.0, 0.1)
    await asyncio.sleep(delay)


def _openai_response_error_code(status_code: int) -> str:
    if status_code == 429:
        return "package_description_openai_rate_limited"
    if status_code in {401, 403}:
        return "package_description_openai_auth_failed"
    if status_code == 400:
        return "package_description_openai_request_rejected"
    if status_code in _OPENAI_TRANSIENT_STATUSES:
        return "package_description_provider_unavailable"
    return "package_description_openai_unavailable"


def _openai_response_error_status(status_code: int) -> int:
    if status_code in _OPENAI_TRANSIENT_STATUSES:
        return 503
    return 502


def _extract_openai_package_description_text(
    response_payload: Mapping[str, Any],
    *,
    prompt_text: str,
) -> str:
    refusal = _extract_openai_refusal(response_payload)
    if refusal:
        _LOG.info(
            "special_offer_package_description_openai_refusal",
            extra={"refusal_category": refusal[:80]},
        )
        raise SpecialOfferDomainError(
            "package_description_openai_refusal",
            status_code=502,
        )
    output_text = _extract_openai_output_text(response_payload)
    if not output_text:
        raise SpecialOfferDomainError(
            "package_description_openai_empty_response",
            status_code=502,
        )
    try:
        parsed = json.loads(output_text)
    except json.JSONDecodeError as exc:
        raise SpecialOfferDomainError(
            "package_description_openai_malformed_response",
            status_code=502,
        ) from exc
    if not isinstance(parsed, Mapping):
        raise SpecialOfferDomainError(
            "package_description_openai_malformed_response",
            status_code=502,
        )
    generated_text = parsed.get("package_description")
    if not isinstance(generated_text, str):
        raise SpecialOfferDomainError(
            "package_description_openai_malformed_response",
            status_code=502,
        )
    return _validate_openai_generated_text(generated_text, prompt_text=prompt_text)


def _validate_openai_generated_text(text: str, *, prompt_text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise SpecialOfferDomainError(
            "package_description_openai_empty_response",
            status_code=502,
        )
    if (
        len(normalized) < _OPENAI_MIN_TEXT_LENGTH
        or len(normalized) > _OPENAI_MAX_TEXT_LENGTH
    ):
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    for line in lines:
        if line.startswith(("#", "-", "*", "•")) or _NUMBERED_LIST_RE.match(line):
            raise SpecialOfferDomainError(
                "package_description_invalid_openai_output",
                status_code=502,
            )
    if _HTML_TAG_RE.search(normalized):
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    paragraphs = [
        " ".join(paragraph.split()).strip()
        for paragraph in re.split(r"\n\s*\n", normalized)
        if paragraph.strip()
    ]
    if len(paragraphs) < 2 or len(paragraphs) > 4:
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    lower_text = normalized.lower()
    if not any(marker in lower_text for marker in (" och ", " att ", " för ", " är ")):
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    if any(marker.lower() in lower_text for marker in _PROMPT_MARKERS):
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    if any(phrase in lower_text for phrase in _BLOCKED_OPENAI_OUTPUT_PHRASES):
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    guidance = _extract_guidance(prompt_text).lower()
    if guidance and guidance in lower_text:
        raise SpecialOfferDomainError(
            "package_description_invalid_openai_output",
            status_code=502,
        )
    return "\n\n".join(paragraphs)


def _extract_openai_output_text(response_payload: Mapping[str, Any]) -> str:
    output_text = response_payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()
    for item in _sequence(response_payload.get("output")):
        if not isinstance(item, Mapping):
            continue
        for content in _sequence(item.get("content")):
            if not isinstance(content, Mapping):
                continue
            text = content.get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()
    return ""


def _extract_openai_refusal(response_payload: Mapping[str, Any]) -> str:
    refusal = response_payload.get("refusal")
    if isinstance(refusal, str) and refusal.strip():
        return _safe_line(refusal)
    for item in _sequence(response_payload.get("output")):
        if not isinstance(item, Mapping):
            continue
        if str(item.get("type") or "").strip().lower() == "refusal":
            return _safe_line(item.get("refusal") or item.get("content") or "refusal")
        for content in _sequence(item.get("content")):
            if not isinstance(content, Mapping):
                continue
            if str(content.get("type") or "").strip().lower() == "refusal":
                return _safe_line(content.get("refusal") or "refusal")
            content_refusal = content.get("refusal")
            if isinstance(content_refusal, str) and content_refusal.strip():
                return _safe_line(content_refusal)
    return ""


def _extract_openai_finish_reason(response_payload: Mapping[str, Any]) -> str:
    finish_reason = response_payload.get("finish_reason")
    if isinstance(finish_reason, str) and finish_reason.strip():
        return _safe_line(finish_reason)
    for item in _sequence(response_payload.get("output")):
        if not isinstance(item, Mapping):
            continue
        finish_reason = item.get("finish_reason")
        if isinstance(finish_reason, str) and finish_reason.strip():
            return _safe_line(finish_reason)
    return ""


def _openai_usage_int(response_payload: Mapping[str, Any], key: str) -> int | None:
    usage = response_payload.get("usage")
    if not isinstance(usage, Mapping):
        return None
    value = usage.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


__all__ = [
    "FAKE_PROVIDER_MODEL",
    "FAKE_PROVIDER_MODEL_VERSION",
    "FAKE_PROVIDER_NAME",
    "FakeSpecialOfferPackageDescriptionProvider",
    "OPENAI_PACKAGE_DESCRIPTION_DEFAULT_MODEL",
    "OPENAI_PACKAGE_DESCRIPTION_ENDPOINT",
    "OPENAI_PACKAGE_DESCRIPTION_PROVIDER_MODEL_VERSION",
    "OPENAI_PACKAGE_DESCRIPTION_PROVIDER_NAME",
    "OpenAIPackageDescriptionProvider",
    "SpecialOfferPackageDescriptionProvider",
    "SpecialOfferPackageDescriptionProviderResult",
    "build_configured_special_offer_package_description_provider",
    "build_fake_package_description_text",
]
