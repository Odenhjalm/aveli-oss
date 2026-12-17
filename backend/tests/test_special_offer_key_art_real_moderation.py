from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app import config as app_config
from app.services import special_offer_key_art_moderation_service as moderation_module
from app.services.special_offers_service import SpecialOfferDomainError

_ASSETS = Path(__file__).parent / "assets" / "key_art_content_gate"
_REAL_SOURCE = _ASSETS / "real_healing.jpg"


def _args(image_bytes: bytes) -> dict:
    return {
        "key_art_input": SimpleNamespace(source_art_input_hash="a" * 64),
        "prompt_bundle": SimpleNamespace(template_hash="b" * 64),
        "provider_result": SimpleNamespace(
            image_bytes=image_bytes,
            provider_generation_id="openai-image:test",
        ),
    }


def _service(transport: httpx.BaseTransport) -> object:
    return moderation_module.OpenAISpecialOfferKeyArtModerationService(
        api_key="test-key",
        transport=transport,
    )


def _ok_response(*, flagged: bool) -> dict:
    return {
        "id": "modr-test-1",
        "model": "omni-moderation-latest",
        "results": [
            {
                "flagged": flagged,
                "categories": {"violence": flagged},
                "category_scores": {"violence": 0.97 if flagged else 0.001},
            }
        ],
    }


# Verify acceptance and confirm that the source image bytes were read.


def test_real_source_is_approved_and_bytes_were_read() -> None:
    image_bytes = _REAL_SOURCE.read_bytes()
    seen_bodies: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_bodies.append(request.content)
        return httpx.Response(200, json=_ok_response(flagged=False))

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(image_bytes)
    )

    assert result.moderation_status == "approved"
    assert result.approved is True
    sent = json.loads(seen_bodies[0])
    encoded = sent["input"][0]["image_url"]["url"]
    assert encoded == (
        "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")
    )


# Check the rejected outcome.


def test_flagged_image_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_response(flagged=True))

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(_REAL_SOURCE.read_bytes())
    )

    assert result.moderation_status == "rejected"
    assert result.reason_code == "openai_moderation_flagged"
    assert result.approved is False


# --- 3. fail-closed: tre felmoder, tre separata tester -----------------------


def test_network_error_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(_REAL_SOURCE.read_bytes())
    )
    assert result.moderation_status == "rejected"
    assert result.reason_code == "key_art_moderation_network_failed_closed"
    assert result.metadata["fail_closed"] is True


def test_timeout_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(_REAL_SOURCE.read_bytes())
    )
    assert result.moderation_status == "rejected"
    assert result.reason_code == "key_art_moderation_timeout_failed_closed"


def test_unexpected_response_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "shape"})

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(_REAL_SOURCE.read_bytes())
    )
    assert result.moderation_status == "rejected"
    assert (
        result.reason_code
        == "key_art_moderation_unexpected_response_failed_closed"
    )


def test_http_error_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "Forbidden"}})

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(_REAL_SOURCE.read_bytes())
    )
    assert result.moderation_status == "rejected"
    assert result.reason_code == "key_art_moderation_http_error_failed_closed"


# --- 4. ursprunget sparas ----------------------------------------------------


def test_origin_is_recorded_in_the_result() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_response(flagged=False))

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(_REAL_SOURCE.read_bytes())
    )

    assert result.moderation_provider == "openai"
    assert result.moderation_provider_version == "omni-moderation-latest"
    assert result.metadata["response_id"] == "modr-test-1"
    assert result.metadata["endpoint"] == (
        "https://api.openai.com/v1/moderations"
    )
    assert result.moderation_payload_hash


# Require the real provider in production and reject the test implementation.


def test_production_gate_admits_real_service_but_not_fake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(
        app_config.settings,
        "openai_api_key",
        "deterministic-test-key",
    )

    real = moderation_module.build_configured_special_offer_key_art_moderation_service()
    assert isinstance(
        real, moderation_module.OpenAISpecialOfferKeyArtModerationService
    )

    with pytest.raises(SpecialOfferDomainError) as exc_info:
        moderation_module.FakeSpecialOfferKeyArtModerationService()
    assert (
        exc_info.value.code == "fake_key_art_moderation_forbidden_in_production"
    )


def test_factory_returns_fake_in_test_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO"):
        monkeypatch.delenv(key, raising=False)
    service = (
        moderation_module.build_configured_special_offer_key_art_moderation_service()
    )
    assert isinstance(
        service, moderation_module.FakeSpecialOfferKeyArtModerationService
    )


def test_empty_bytes_fail_closed_before_any_network_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError('empty bytes must never trigger a network request')

    result = _service(httpx.MockTransport(handler)).moderate_image(
        **_args(b"")
    )
    assert result.moderation_status == "rejected"
    assert result.reason_code == "key_art_moderation_missing_image_bytes"
