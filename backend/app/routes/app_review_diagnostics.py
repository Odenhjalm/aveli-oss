from __future__ import annotations

from typing import Any, Mapping

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from ..config import _PRODUCTION_ENVS, _app_env_lower
from ..services.app_review_diagnostic_report import (
    render_report,
)
from ..services.app_review_audit_store import get_default_audit_event_store
from ..services.app_review_explanation import (
    AppReviewExplanation,
    AppReviewExplanationEngine,
)
from ..services.app_review_preflight import AppReviewPreFlightEngine, PreFlightReport
from ..services.counterfactual_execution import CounterfactualScenario

router = APIRouter(prefix="/flow", tags=["app-review-diagnostics"])


_CERTIFICATE_CHAIN_KEYS = frozenset(
    {
        "index",
        "subject",
        "issuer",
        "serial_number",
        "not_before",
        "not_after",
        "sha256_fingerprint",
        "spki_sha256_fingerprint",
        "is_self_signed",
        "is_terminal_candidate",
    }
)
_TRUST_COMPARISON_KEYS = frozenset(
    {
        "apple_roots_loaded_count",
        "xcode_roots_loaded_count",
        "apple_root_fingerprints_sha256",
        "xcode_root_fingerprints_sha256",
        "terminal_cert_sha256",
        "terminal_subject",
        "terminal_issuer",
        "terminal_matches_apple_root",
        "terminal_matches_xcode_root",
    }
)


class AppleJwsCertificateMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int | None = None
    subject: str | None = None
    issuer: str | None = None
    serial_number: str | None = None
    not_before: str | None = None
    not_after: str | None = None
    sha256_fingerprint: str | None = None
    spki_sha256_fingerprint: str | None = None
    is_self_signed: bool | None = None
    is_terminal_candidate: bool | None = None


class AppleJwsTrustComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    apple_roots_loaded_count: int | None = None
    xcode_roots_loaded_count: int | None = None
    apple_root_fingerprints_sha256: list[str] = Field(default_factory=list)
    xcode_root_fingerprints_sha256: list[str] = Field(default_factory=list)
    terminal_cert_sha256: str | None = None
    terminal_subject: str | None = None
    terminal_issuer: str | None = None
    terminal_matches_apple_root: bool | None = None
    terminal_matches_xcode_root: bool | None = None


class AppleJwsTrustDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_id: str
    request_id: str | None = None
    product_id: str | None = None
    purchase_event_type: str | None = None
    stage: str | None = None
    http_status_code: int | None = None
    detail: str | None = None
    error_code: str | None = None
    failure_reason_class: str | None = None
    cluster_type: str | None = None
    jws_certificate_chain: list[AppleJwsCertificateMetadata] = Field(
        default_factory=list
    )
    jws_trust_comparison: AppleJwsTrustComparison = Field(
        default_factory=AppleJwsTrustComparison
    )
    settlement_reached: bool


def _normalized_flow_id(flow_id: str) -> str:
    normalized = str(flow_id or "").strip()
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="flow_id must be non-empty",
        )
    if len(normalized) > 128:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="flow_id must be 128 characters or fewer",
        )
    return normalized


def _ensure_apple_jws_trust_surface_enabled() -> None:
    if _app_env_lower() in _PRODUCTION_ENVS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not found",
        )


def _event_fields(event: Mapping[str, Any]) -> dict[str, Any]:
    fields = event.get("fields")
    if isinstance(fields, Mapping):
        return dict(fields)
    data = event.get("data")
    if isinstance(data, Mapping):
        return dict(data)
    return dict(event)


def _safe_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized[:240] if normalized else None


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None


def _safe_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    safe: list[str] = []
    for item in value[:16]:
        text = _safe_text(item)
        if text is not None:
            safe.append(text)
    return safe


def _safe_certificate_chain(value: Any) -> list[AppleJwsCertificateMetadata]:
    if not isinstance(value, list):
        return []
    safe_chain: list[AppleJwsCertificateMetadata] = []
    for raw_cert in value[:8]:
        if not isinstance(raw_cert, Mapping):
            continue
        filtered = {
            key: raw_cert[key] for key in _CERTIFICATE_CHAIN_KEYS if key in raw_cert
        }
        if not filtered:
            continue
        safe_chain.append(
            AppleJwsCertificateMetadata(
                index=_safe_int(filtered.get("index")),
                subject=_safe_text(filtered.get("subject")),
                issuer=_safe_text(filtered.get("issuer")),
                serial_number=_safe_text(filtered.get("serial_number")),
                not_before=_safe_text(filtered.get("not_before")),
                not_after=_safe_text(filtered.get("not_after")),
                sha256_fingerprint=_safe_text(filtered.get("sha256_fingerprint")),
                spki_sha256_fingerprint=_safe_text(
                    filtered.get("spki_sha256_fingerprint")
                ),
                is_self_signed=_safe_bool(filtered.get("is_self_signed")),
                is_terminal_candidate=_safe_bool(filtered.get("is_terminal_candidate")),
            )
        )
    return safe_chain


def _safe_trust_comparison(value: Any) -> AppleJwsTrustComparison:
    if not isinstance(value, Mapping):
        return AppleJwsTrustComparison()
    filtered = {key: value[key] for key in _TRUST_COMPARISON_KEYS if key in value}
    return AppleJwsTrustComparison(
        apple_roots_loaded_count=_safe_int(filtered.get("apple_roots_loaded_count")),
        xcode_roots_loaded_count=_safe_int(filtered.get("xcode_roots_loaded_count")),
        apple_root_fingerprints_sha256=_safe_string_list(
            filtered.get("apple_root_fingerprints_sha256")
        ),
        xcode_root_fingerprints_sha256=_safe_string_list(
            filtered.get("xcode_root_fingerprints_sha256")
        ),
        terminal_cert_sha256=_safe_text(filtered.get("terminal_cert_sha256")),
        terminal_subject=_safe_text(filtered.get("terminal_subject")),
        terminal_issuer=_safe_text(filtered.get("terminal_issuer")),
        terminal_matches_apple_root=_safe_bool(
            filtered.get("terminal_matches_apple_root")
        ),
        terminal_matches_xcode_root=_safe_bool(
            filtered.get("terminal_matches_xcode_root")
        ),
    )


def _settlement_reached(events: list[Mapping[str, Any]]) -> bool:
    for event in events:
        fields = _event_fields(event)
        stage = _safe_text(fields.get("stage") or event.get("stage"))
        if stage == "SETTLEMENT_HANDOFF":
            return True
        if _safe_text(fields.get("settlement_event_id")):
            return True
        if _safe_text(fields.get("response_status")) == "settled":
            return True
        if _safe_text(fields.get("status")) == "settled":
            return True
    return False


def _apple_jws_trust_event(
    events: list[Mapping[str, Any]],
) -> dict[str, Any] | None:
    candidates: list[dict[str, Any]] = []
    for event in events:
        fields = _event_fields(event)
        if "jws_certificate_chain" in fields or "jws_trust_comparison" in fields:
            candidates.append(fields)
    return candidates[-1] if candidates else None


def _trust_comparison_has_metadata(value: AppleJwsTrustComparison) -> bool:
    return any(
        item not in (None, [])
        for item in value.model_dump(mode="json", exclude_none=False).values()
    )


def _build_apple_jws_trust_diagnostic(flow_id: str) -> AppleJwsTrustDiagnostic:
    events = get_default_audit_event_store().list_by_flow_id(flow_id)
    event = _apple_jws_trust_event(events)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="apple_jws_trust_metadata_not_found",
        )

    chain = _safe_certificate_chain(event.get("jws_certificate_chain"))
    trust = _safe_trust_comparison(event.get("jws_trust_comparison"))
    if not chain and not _trust_comparison_has_metadata(trust):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="apple_jws_trust_metadata_not_found",
        )

    return AppleJwsTrustDiagnostic(
        flow_id=flow_id,
        request_id=_safe_text(event.get("request_id")),
        product_id=_safe_text(event.get("product_id")),
        purchase_event_type=_safe_text(event.get("purchase_event_type")),
        stage=_safe_text(event.get("stage")),
        http_status_code=_safe_int(event.get("http_status_code")),
        detail=_safe_text(event.get("detail")),
        error_code=_safe_text(event.get("error_code")),
        failure_reason_class=_safe_text(event.get("failure_reason_class")),
        cluster_type=_safe_text(event.get("cluster_type")),
        jws_certificate_chain=chain,
        jws_trust_comparison=trust,
        settlement_reached=_settlement_reached(events),
    )


@router.get(
    "/{flow_id}/explain",
    response_model=AppReviewExplanation,
    response_model_exclude_none=False,
)
async def explain_flow(flow_id: str) -> AppReviewExplanation:
    return AppReviewExplanationEngine().build_explanation(_normalized_flow_id(flow_id))


@router.get("/{flow_id}/report", response_class=PlainTextResponse)
async def report_flow(flow_id: str) -> PlainTextResponse:
    explanation = AppReviewExplanationEngine().build_explanation(
        _normalized_flow_id(flow_id)
    )
    return PlainTextResponse(
        render_report(explanation),
        media_type="text/markdown; charset=utf-8",
    )


@router.get(
    "/{flow_id}/apple-jws-trust",
    response_model=AppleJwsTrustDiagnostic,
    response_model_exclude_none=False,
)
async def apple_jws_trust_flow(flow_id: str) -> AppleJwsTrustDiagnostic:
    _ensure_apple_jws_trust_surface_enabled()
    return _build_apple_jws_trust_diagnostic(_normalized_flow_id(flow_id))


@router.get(
    "/{flow_id}/preflight",
    response_model=PreFlightReport,
    response_model_exclude_none=False,
)
async def preflight_flow(flow_id: str) -> PreFlightReport:
    return AppReviewPreFlightEngine().run_preflight(
        flow_id=_normalized_flow_id(flow_id)
    )


@router.post(
    "/{flow_id}/preflight-simulate",
    response_model=PreFlightReport,
    response_model_exclude_none=False,
)
async def preflight_simulate_flow(
    flow_id: str,
    scenario: CounterfactualScenario,
) -> PreFlightReport:
    return AppReviewPreFlightEngine().run_preflight(
        flow_id=_normalized_flow_id(flow_id),
        scenario=scenario,
    )
