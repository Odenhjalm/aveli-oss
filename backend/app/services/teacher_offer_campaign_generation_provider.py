"""Dedicated typed provider boundary for campaign occurrence letters."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence

import httpx

from ..config import settings
from .teacher_offer_campaign_generation_input_service import (
    TeacherOfferCampaignGenerationInput,
)
from .teacher_offer_campaign_generation_prompt_service import (
    TeacherOfferCampaignGenerationPrompt,
)


OUTPUT_SCHEMA_VERSION = "teacher_offer_campaign_occurrence_sequence_output_v1"
FAKE_PROVIDER_NAME = "fake_aveli_teacher_offer_campaign_provider"
FAKE_PROVIDER_MODEL = "deterministic_swedish_campaign_writer_v1"
FAKE_PROVIDER_MODEL_VERSION = "v1"
OPENAI_PROVIDER_NAME = "openai"
OPENAI_PROVIDER_MODEL_VERSION = "responses-api-v1"
OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
OPENAI_RESPONSES_ENDPOINT = "/v1/responses"

_FIELDS = ("subject", "heading", "body", "closing", "cta_label")
_LIMITS = {
    "subject": 160,
    "heading": 120,
    "body": 4000,
    "closing": 400,
    "cta_label": 40,
}
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_HTML_RE = re.compile(r"<[^>]+>")
_MARKDOWN_LINE_RE = re.compile(r"(?m)^\s*(?:#{1,6}|[-*+]\s|\d+[.)]\s)")
_URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
_SWEDISH_SIGNAL_RE = re.compile(
    r"\b(?:och|att|för|är|du|dig|din|ditt|med|en|ett|till|som)\b",
    re.IGNORECASE,
)


class CampaignGenerationProviderError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        status_code: int = 502,
        indeterminate: bool = False,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.indeterminate = bool(indeterminate)


@dataclass(frozen=True, slots=True)
class TeacherOfferCampaignGenerationProviderResult:
    output_payload: dict[str, Any]
    provider_name: str
    provider_model: str
    provider_model_version: str | None
    provider_generation_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


class TeacherOfferCampaignGenerationProvider(Protocol):
    provider_name: str
    provider_model: str
    provider_model_version: str | None

    async def generate(
        self,
        *,
        generation_input: TeacherOfferCampaignGenerationInput,
        prompt: TeacherOfferCampaignGenerationPrompt,
    ) -> TeacherOfferCampaignGenerationProviderResult:
        ...


class FakeTeacherOfferCampaignGenerationProvider:
    provider_name = FAKE_PROVIDER_NAME
    provider_model = FAKE_PROVIDER_MODEL
    provider_model_version = FAKE_PROVIDER_MODEL_VERSION

    def __init__(self, *, fail_occurrence_ids: Sequence[str] = ()) -> None:
        self._fail_occurrence_ids = {str(value) for value in fail_occurrence_ids}
        self.call_count = 0

    async def generate(
        self,
        *,
        generation_input: TeacherOfferCampaignGenerationInput,
        prompt: TeacherOfferCampaignGenerationPrompt,
    ) -> TeacherOfferCampaignGenerationProviderResult:
        self.call_count += 1
        occurrence_id = prompt.assigned_occurrence_ids[0]
        if occurrence_id in self._fail_occurrence_ids:
            raise CampaignGenerationProviderError(
                "campaign_generation_fake_provider_failure",
                status_code=503,
            )
        occurrence = next(
            item
            for item in generation_input.payload["occurrences"]
            if item["occurrence_id"] == occurrence_id
        )
        package = generation_input.payload["package"]
        title = str(package["product"]["title"]).strip()
        description = str(package["approved_description"]["text"]).strip()
        letter = _fake_letter(
            occurrence=occurrence,
            title=title,
            description=description,
        )
        output = {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "occurrences": [{"occurrence_id": occurrence_id, **letter}],
        }
        digest = hashlib.sha256(
            (
                generation_input.input_hash
                + "\0"
                + occurrence_id
                + "\0"
                + json.dumps(output, ensure_ascii=False, sort_keys=True)
            ).encode("utf-8")
        ).hexdigest()
        return TeacherOfferCampaignGenerationProviderResult(
            output_payload=output,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=f"fake-campaign-letter:{digest}",
            metadata={
                "fake_provider": True,
                "attempt_count": 1,
                "assigned_occurrence_ids": [occurrence_id],
                "input_hash": generation_input.input_hash,
            },
        )


class OpenAITeacherOfferCampaignGenerationProvider:
    provider_name = OPENAI_PROVIDER_NAME
    provider_model_version = OPENAI_PROVIDER_MODEL_VERSION

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-6-astra",
        timeout_seconds: float = 60.0,
        max_output_tokens: int = 4000,
    ) -> None:
        self._api_key = str(api_key or "").strip()
        if not self._api_key:
            raise CampaignGenerationProviderError(
                "campaign_generation_openai_api_key_required", status_code=503
            )
        self.provider_model = str(model or "").strip() or "gpt-6-astra"
        self._timeout_seconds = max(1.0, float(timeout_seconds))
        self._max_output_tokens = max(512, min(int(max_output_tokens), 16000))

    async def generate(
        self,
        *,
        generation_input: TeacherOfferCampaignGenerationInput,
        prompt: TeacherOfferCampaignGenerationPrompt,
    ) -> TeacherOfferCampaignGenerationProviderResult:
        occurrence_id = prompt.assigned_occurrence_ids[0]
        payload = _openai_payload(
            model=self.provider_model,
            prompt_text=prompt.prompt_text,
            occurrence_id=occurrence_id,
            max_output_tokens=self._max_output_tokens,
        )
        timeout = httpx.Timeout(
            self._timeout_seconds,
            connect=min(10.0, self._timeout_seconds),
        )
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    OPENAI_RESPONSES_URL,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            # Provider acceptance is unknowable after transport ambiguity. V1
            # deliberately does not replay the request blindly.
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_outcome_indeterminate",
                status_code=503,
                indeterminate=True,
            ) from exc

        if response.status_code >= 500:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_outcome_indeterminate",
                status_code=503,
                indeterminate=True,
            )
        if response.status_code == 429:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_rate_limited", status_code=503
            )
        if response.status_code >= 400:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_request_rejected", status_code=502
            )
        try:
            response_payload = response.json()
        except ValueError as exc:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_malformed_response"
            ) from exc
        if not isinstance(response_payload, Mapping):
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_malformed_response"
            )
        refusal = _extract_refusal(response_payload)
        if refusal:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_refusal"
            )
        output_text = _extract_output_text(response_payload)
        try:
            parsed = json.loads(output_text)
        except (TypeError, json.JSONDecodeError) as exc:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_malformed_response"
            ) from exc
        output = validate_generation_output(
            parsed,
            assigned_occurrence_ids=prompt.assigned_occurrence_ids,
        )
        response_id = str(response_payload.get("id") or "").strip()
        if not response_id:
            raise CampaignGenerationProviderError(
                "campaign_generation_provider_malformed_response"
            )
        return TeacherOfferCampaignGenerationProviderResult(
            output_payload=output,
            provider_name=self.provider_name,
            provider_model=self.provider_model,
            provider_model_version=self.provider_model_version,
            provider_generation_id=response_id,
            metadata={
                "endpoint": OPENAI_RESPONSES_ENDPOINT,
                "attempt_count": 1,
                "automatic_retry": False,
                "provider_response_model": str(response_payload.get("model") or ""),
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "input_tokens": _usage_int(response_payload, "input_tokens"),
                "output_tokens": _usage_int(response_payload, "output_tokens"),
                "total_tokens": _usage_int(response_payload, "total_tokens"),
                "max_output_tokens": self._max_output_tokens,
                "input_hash": generation_input.input_hash,
            },
        )


def build_configured_teacher_offer_campaign_generation_provider() -> (
    TeacherOfferCampaignGenerationProvider
):
    configured = str(
        getattr(settings, "teacher_offer_campaign_generation_provider", "fake")
        or "fake"
    ).strip().lower()
    if configured == "fake":
        return FakeTeacherOfferCampaignGenerationProvider()
    if configured == "openai":
        return OpenAITeacherOfferCampaignGenerationProvider(
            api_key=str(getattr(settings, "openai_api_key", "") or ""),
            model=str(
                getattr(
                    settings,
                    "teacher_offer_campaign_generation_openai_model",
                    "gpt-6-astra",
                )
            ),
            timeout_seconds=float(
                getattr(
                    settings,
                    "teacher_offer_campaign_generation_openai_timeout_seconds",
                    60.0,
                )
            ),
            max_output_tokens=int(
                getattr(
                    settings,
                    "teacher_offer_campaign_generation_openai_max_output_tokens",
                    4000,
                )
            ),
        )
    raise CampaignGenerationProviderError(
        "campaign_generation_provider_invalid_config", status_code=503
    )


def validate_generation_output(
    payload: Any,
    *,
    assigned_occurrence_ids: Sequence[str],
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != {
        "schema_version",
        "occurrences",
    }:
        raise CampaignGenerationProviderError("campaign_generation_output_invalid")
    if payload.get("schema_version") != OUTPUT_SCHEMA_VERSION:
        raise CampaignGenerationProviderError("campaign_generation_output_invalid")
    rows = payload.get("occurrences")
    if not isinstance(rows, list):
        raise CampaignGenerationProviderError("campaign_generation_output_invalid")
    expected = [str(value) for value in assigned_occurrence_ids]
    actual = [
        str(row.get("occurrence_id") or "") if isinstance(row, Mapping) else ""
        for row in rows
    ]
    if len(actual) != len(set(actual)) or sorted(actual) != sorted(expected):
        raise CampaignGenerationProviderError("campaign_generation_output_invalid")

    normalized_rows: list[dict[str, str]] = []
    for raw in rows:
        if not isinstance(raw, Mapping) or set(raw) != {
            "occurrence_id",
            *_FIELDS,
        }:
            raise CampaignGenerationProviderError("campaign_generation_output_invalid")
        normalized = {"occurrence_id": str(raw["occurrence_id"])}
        language_sample: list[str] = []
        for field_name in _FIELDS:
            value = str(raw[field_name]).replace("\r\n", "\n").replace("\r", "\n").strip()
            if not value or len(value) > _LIMITS[field_name]:
                raise CampaignGenerationProviderError("campaign_generation_output_invalid")
            if _CONTROL_RE.search(value) or _HTML_RE.search(value):
                raise CampaignGenerationProviderError("campaign_generation_output_invalid")
            if _MARKDOWN_LINE_RE.search(value) or _URL_RE.search(value):
                raise CampaignGenerationProviderError("campaign_generation_output_invalid")
            normalized[field_name] = value
            language_sample.append(value)
        if not _SWEDISH_SIGNAL_RE.search(" ".join(language_sample)):
            raise CampaignGenerationProviderError("campaign_generation_output_not_swedish")
        normalized_rows.append(normalized)
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "occurrences": normalized_rows,
    }


def _fake_letter(
    *, occurrence: Mapping[str, Any], title: str, description: str
) -> dict[str, str]:
    ordinal = int(occurrence["ordinal"])
    total = int(occurrence["total"])
    is_final = bool(occurrence["is_final_occurrence"])
    final_deadline = bool(occurrence["campaign_end_inside_authorized_send_window"])
    if total == 1:
        subject = f"En inbjudan till {title}"
        heading = f"Upptäck {title}"
        lead = "Jag vill bjuda in dig att upptäcka erbjudandet."
    elif ordinal == 1:
        subject = f"Nu öppnar {title}"
        heading = "En ny möjlighet för dig"
        lead = "Det här är början på kampanjen och en inbjudan att se helheten."
    elif is_final and final_deadline:
        subject = f"Sista chansen att ta del av {title}"
        heading = "Kampanjen avslutas snart"
        lead = "Det här är kampanjens sista brev och den fastställda tiden närmar sig."
    elif is_final:
        subject = f"Ett sista brev om {title}"
        heading = "Ta en sista titt på erbjudandet"
        lead = "Det här är kampanjens sista planerade brev, men kampanjens slut ligger senare."
    else:
        subject = f"En påminnelse om {title}"
        heading = f"Steg {ordinal} av {total}"
        lead = "Jag vill påminna om erbjudandet och vad den sammanhållna resan kan öppna."
    safe_description = " ".join(description.split())[:3000].strip()
    body = f"{lead}\n\n{safe_description}"
    closing = f"Detta är brev {ordinal} av {total}; läs gärna mer när det passar dig."
    return {
        "subject": subject[:160],
        "heading": heading[:120],
        "body": body[:4000],
        "closing": closing[:400],
        "cta_label": "Se erbjudandet",
    }


def _openai_payload(
    *, model: str, prompt_text: str, occurrence_id: str, max_output_tokens: int
) -> dict[str, Any]:
    letter_properties = {
        "occurrence_id": {"type": "string", "const": occurrence_id},
        **{
            field_name: {
                "type": "string",
                "minLength": 1,
                "maxLength": _LIMITS[field_name],
            }
            for field_name in _FIELDS
        },
    }
    return {
        "model": model,
        "input": prompt_text,
        "store": False,
        "max_output_tokens": max_output_tokens,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "teacher_offer_campaign_occurrence_sequence",
                "strict": True,
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "schema_version": {
                            "type": "string",
                            "const": OUTPUT_SCHEMA_VERSION,
                        },
                        "occurrences": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 1,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": letter_properties,
                                "required": ["occurrence_id", *_FIELDS],
                            },
                        },
                    },
                    "required": ["schema_version", "occurrences"],
                },
            }
        },
    }


def _extract_output_text(payload: Mapping[str, Any]) -> str:
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    for item in payload.get("output") or []:
        if not isinstance(item, Mapping):
            continue
        for content in item.get("content") or []:
            if isinstance(content, Mapping) and isinstance(content.get("text"), str):
                if content["text"].strip():
                    return content["text"].strip()
    return ""


def _extract_refusal(payload: Mapping[str, Any]) -> str:
    direct = payload.get("refusal")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    for item in payload.get("output") or []:
        if not isinstance(item, Mapping):
            continue
        for content in item.get("content") or []:
            if isinstance(content, Mapping) and content.get("type") == "refusal":
                return str(content.get("refusal") or "refusal")
    return ""


def _usage_int(payload: Mapping[str, Any], key: str) -> int | None:
    usage = payload.get("usage")
    value = usage.get(key) if isinstance(usage, Mapping) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


__all__ = [
    "CampaignGenerationProviderError",
    "FakeTeacherOfferCampaignGenerationProvider",
    "OpenAITeacherOfferCampaignGenerationProvider",
    "OUTPUT_SCHEMA_VERSION",
    "TeacherOfferCampaignGenerationProvider",
    "TeacherOfferCampaignGenerationProviderResult",
    "build_configured_teacher_offer_campaign_generation_provider",
    "validate_generation_output",
]
