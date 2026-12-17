from __future__ import annotations

from io import BytesIO
import logging
from pathlib import Path
import subprocess

import pytest

from backend.bootstrap import preflight
from app.services import special_offer_composition_service as composition
from app.services.special_offers_service import SpecialOfferDomainError

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSITION_SOURCE = (
    REPO_ROOT / "backend" / "app" / "services" / "special_offer_composition_service.py"
)


def _source_png_bytes() -> bytes:
    image_module = pytest.importorskip("PIL.Image")
    output = BytesIO()
    image = image_module.new("RGB", (96, 96), (28, 84, 120))
    try:
        image.save(output, format="PNG")
    finally:
        image.close()
    return output.getvalue()


def test_composition_asset_manifest_uses_backend_owned_paths() -> None:
    manifest = composition.special_offer_composition_asset_manifest()

    assert (
        Path(manifest["logo"])
        == REPO_ROOT / "backend" / "assets" / "loggo_clean.png"
    )
    assert (
        Path(manifest["price_font"])
        == REPO_ROOT / "backend" / "assets" / "fonts" / "NotoSans-Bold.ttf"
    )


def test_composition_service_no_longer_references_frontend_fonts() -> None:
    source = COMPOSITION_SOURCE.read_text(encoding="utf-8")

    assert "frontend/fonts" not in source.replace("\\", "/")
    assert '"frontend" / "fonts"' not in source


def test_gitignore_allows_required_backend_composition_assets() -> None:
    for asset_path in (
        "backend/assets/loggo_clean.png",
        "backend/assets/fonts/NotoSans-Bold.ttf",
    ):
        try:
            result = subprocess.run(
                ["git", "check-ignore", "-q", "--no-index", asset_path],
                cwd=REPO_ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError:
            pytest.skip("git is not available")

        assert result.returncode == 1
        assert result.stdout == ""


def test_preflight_runtime_image_inventory_requires_composition_assets() -> None:
    repo_authority = preflight._classify_repo(REPO_ROOT)
    runtime_files = repo_authority["runtime_image"]["required_files"]

    assert runtime_files["special_offer_logo"] == {
        "path": "backend/assets/loggo_clean.png",
        "present": True,
    }
    assert runtime_files["special_offer_price_font"] == {
        "path": "backend/assets/fonts/NotoSans-Bold.ttf",
        "present": True,
    }


def test_missing_logo_fails_deterministically(monkeypatch, tmp_path, caplog) -> None:
    missing_logo = tmp_path / "missing-logo.png"
    monkeypatch.setattr(composition, "_LOGO_PATH", missing_logo)
    caplog.set_level(logging.ERROR, logger=composition.__name__)

    with pytest.raises(SpecialOfferDomainError) as exc_info:
        composition.validate_special_offer_composition_assets(
            special_offer_id="asset-test"
        )

    assert exc_info.value.code == "special_offer_domain_unavailable"
    assert exc_info.value.status_code == 503
    assert exc_info.value.context == {
        "asset": "logo",
        "path": str(missing_logo),
        "stage": "logo_load_started",
    }
    record = _asset_failure_record(caplog.records, asset="logo")
    assert record.stage == "logo_load_started"
    assert record.path == str(missing_logo)
    assert record.exists is False
    assert record.readable is False
    assert record.error_code == "special_offer_domain_unavailable"


def test_missing_font_fails_deterministically(monkeypatch, tmp_path, caplog) -> None:
    missing_font = tmp_path / "missing-font.ttf"
    monkeypatch.setattr(composition, "_FONT_PATH", missing_font)
    caplog.set_level(logging.ERROR, logger=composition.__name__)

    with pytest.raises(SpecialOfferDomainError) as exc_info:
        composition.validate_special_offer_composition_assets(
            special_offer_id="asset-test"
        )

    assert exc_info.value.code == "special_offer_domain_unavailable"
    assert exc_info.value.status_code == 503
    assert exc_info.value.context == {
        "asset": "price_font",
        "path": str(missing_font),
        "stage": "font_load_started",
    }
    record = _asset_failure_record(caplog.records, asset="price_font")
    assert record.stage == "font_load_started"
    assert record.path == str(missing_font)
    assert record.exists is False
    assert record.readable is False
    assert record.error_code == "special_offer_domain_unavailable"


@pytest.mark.anyio("asyncio")
async def test_prepare_image_stage_loads_backend_logo_and_font() -> None:
    composition.validate_special_offer_composition_assets()

    image_bytes = await composition.compose_special_offer_image(
        sources=[
            composition.SpecialOfferCompositionSource(
                image_bytes=_source_png_bytes(),
                course_id="course-1",
                selected_position=1,
                group_position=1,
            )
        ],
        price_amount_cents=1900,
        product_title="Premiumerbjudande",
        product_tagline="Aveli",
        special_offer_id="asset-test",
    )

    assert image_bytes.startswith(b"\xff\xd8")
    assert image_bytes.endswith(b"\xff\xd9")


def _asset_failure_record(records, *, asset: str):
    matching = [
        record
        for record in records
        if getattr(record, "event", None)
        == "special_offer_composition_asset_unavailable"
        and getattr(record, "asset", None) == asset
    ]
    assert matching
    return matching[-1]
