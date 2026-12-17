from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import special_offer_hybrid_composite_service as hybrid
from app.services import special_offer_key_art_moderation_service as moderation_module
from app.services import special_offer_key_art_provider as provider_module
from app.services.special_offers_service import SpecialOfferDomainError

pytestmark = pytest.mark.anyio("asyncio")

_ASSETS = Path(__file__).parent / "assets" / "key_art_content_gate"
_EMPTY_REAL_IMAGE = _ASSETS / "empty_fake_gradient_healing_73ee8007.jpg"
_REAL_SOURCES = sorted(_ASSETS.glob("real_*.jpg"))

_CLOUD_KEYS = ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO")


def _enter_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLY_APP_NAME", "aveli")


def _enter_test_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _CLOUD_KEYS:
        monkeypatch.delenv(key, raising=False)


def _fake_generation_args() -> dict:
    return {
        "key_art_input": SimpleNamespace(source_art_input_hash="a" * 64),
        "prompt_bundle": SimpleNamespace(template_hash="b" * 64),
        "reference_images": (),
    }


def _compose_kwargs(source_art_bytes: bytes) -> dict:
    cover_bytes = _REAL_SOURCES[0].read_bytes()
    return {
        "source_art_bytes": source_art_bytes,
        "sources": [
            {
                "image_bytes": cover_bytes,
                "course_id": "11111111-1111-1111-1111-111111111111",
                "selected_position": 1,
                "group_position": 1,
            }
        ],
        "price_amount_cents": 390_000,
        "price_currency": "sek",
        "product_title": "Grindtest",
        "product_tagline": None,
        "special_offer_id": None,
    }


def test_fixtures_exist() -> None:
    assert _EMPTY_REAL_IMAGE.is_file()
    assert len(_REAL_SOURCES) == 6


# --- 1. fejkprovidern i produktionskonfiguration kastar ----------------------


def test_fake_provider_raises_in_production_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enter_production(monkeypatch)
    with pytest.raises(SpecialOfferDomainError) as exc_info:
        provider_module.FakeSpecialOfferKeyArtProvider()
    assert exc_info.value.code == "fake_key_art_provider_forbidden_in_production"


# --- 2. fejkmodereringen i produktionskonfiguration kastar -------------------


def test_fake_moderation_raises_in_production_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enter_production(monkeypatch)
    with pytest.raises(SpecialOfferDomainError) as exc_info:
        moderation_module.FakeSpecialOfferKeyArtModerationService()
    assert (
        exc_info.value.code == "fake_key_art_moderation_forbidden_in_production"
    )


# Allow both providers in the test environment.


async def test_fake_provider_and_moderation_work_in_test_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enter_test_runtime(monkeypatch)
    provider = provider_module.FakeSpecialOfferKeyArtProvider()
    result = await provider.generate(**_fake_generation_args())
    assert result.image_bytes
    assert result.provider_name == "fake_aveli_key_art_provider"

    moderation = moderation_module.FakeSpecialOfferKeyArtModerationService()
    moderated = moderation.moderate_image(
        key_art_input=SimpleNamespace(source_art_input_hash="a" * 64),
        prompt_bundle=SimpleNamespace(template_hash="b" * 64),
        provider_result=result,
    )
    assert moderated.moderation_status == "approved"


# Reject a base layer without pixel variation.


def test_composer_rejects_the_real_empty_source_art() -> None:
    with pytest.raises(SpecialOfferDomainError) as exc_info:
        hybrid.compose_special_offer_hybrid_image_bytes(
            **_compose_kwargs(_EMPTY_REAL_IMAGE.read_bytes())
        )
    assert exc_info.value.code == "key_art_source_without_content"


# Accept all six bound image sources.


@pytest.mark.parametrize(
    "fixture", _REAL_SOURCES, ids=[p.stem for p in _REAL_SOURCES]
)
def test_composer_accepts_every_real_bound_source(fixture: Path) -> None:
    image_bytes = hybrid.compose_special_offer_hybrid_image_bytes(
        **_compose_kwargs(fixture.read_bytes())
    )
    assert image_bytes[:2] == b"\xff\xd8"  # JPEG




def _title_fit(text: str, *, tagline: bool = False):
    from PIL import Image, ImageDraw

    overlay = Image.new("RGBA", (1600, 1000), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    left, top, right, safe_bottom = hybrid._HYBRID_TITLE_SAFE_BOX
    reserved = 104 if tagline else 0
    return hybrid._fit_hybrid_title_lines(
        draw=draw,
        text=text,
        max_width=right - left,
        max_height=(safe_bottom - top) - reserved,
        special_offer_id=None,
        extended_max_height=(hybrid._HYBRID_TITLE_EXTENDED_BOTTOM - top) - reserved,
    )


def _assert_lines_carry_whole_title(lines, title: str) -> None:
    for line in lines:
        assert "…" not in line and "..." not in line
    rebuilt = "".join(line.replace(" ", "") for line in lines).replace("-", "")
    assert rebuilt == title.replace(" ", "").replace("-", "")


def test_angla_title_renders_complete() -> None:
    title = "Exempelkurs i tre delar"
    _font, lines, _lh = _title_fit(title)
    _assert_lines_carry_whole_title(lines, title)


def test_meditation_title_renders_complete_with_tagline() -> None:
    title = "Diplomerande Spirituell MEDITATIONSCOACH i tre steg"
    _font, lines, _lh = _title_fit(title, tagline=True)
    _assert_lines_carry_whole_title(lines, title)


def test_impossible_title_crashes_instead_of_truncating() -> None:
    with pytest.raises(SpecialOfferDomainError) as exc_info:
        _title_fit("X" * 400)
    assert exc_info.value.code == "product_title_does_not_fit"


def test_title_floor_is_the_tagline_ceiling() -> None:
    assert hybrid._HYBRID_TITLE_FLOOR_FONT_SIZE == 40
