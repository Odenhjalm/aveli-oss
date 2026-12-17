from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app.services import special_offer_social_preview_service as service


pytestmark = pytest.mark.anyio("asyncio")

OFFER_ID = "33333333-3333-3333-3333-333333333333"
KEY_ART_GENERATION_ID = "44444444-4444-4444-4444-444444444444"
PRIVATE_TEACHER_ID = "55555555-5555-5555-5555-555555555555"


class _FakeStorage:
    def public_url(self, path: str) -> str:
        return f"https://storage.test/public-media/{path}"


def _social_preview_row(
    *,
    source_path: str | None = (
        "media/derived/special-offer-key-art/"
        f"{OFFER_ID}/input-hash/{KEY_ART_GENERATION_ID}/source.jpg"
    ),
    source_format: str | None = "jpg",
    package_description: str | None = "A grounded package for deeper practice.",
) -> dict[str, object]:
    return {
        "special_offer_id": UUID(OFFER_ID),
        "product_title": 'Offer <Title> & "Glow"',
        "product_description": "Product surface description.",
        "product_tagline": "A quiet public tagline.",
        "lifecycle_status": "active",
        "product_title_ready": True,
        "product_surface_ready_for_discovery": True,
        "package_description": package_description,
        "key_art_generation_id": UUID(KEY_ART_GENERATION_ID),
        "key_art_media_asset_id": UUID("66666666-6666-6666-6666-666666666666"),
        "source_media_playback_object_path": source_path,
        "source_media_playback_format": source_format,
        "source_media_content_hash": "a" * 64,
        "key_art_output_size": "1536x1024",
        "teacher_id": PRIVATE_TEACHER_ID,
        "user_id": "private-user-id",
        "campaign_id": "private-campaign",
        "referrer_user_id": "private-referrer",
        "token_hash": "private-token-hash",
        "created_at": datetime.now(timezone.utc),
    }


def _patch_preview_dependencies(monkeypatch, row: dict[str, object] | None) -> None:
    async def fake_get_public_offer_social_preview_row(_conn, *, special_offer_id):
        assert str(special_offer_id) == OFFER_ID
        return row

    monkeypatch.setattr(
        service.social_preview_repo,
        "get_public_offer_social_preview_row",
        fake_get_public_offer_social_preview_row,
    )
    monkeypatch.setattr(
        service.storage_service,
        "get_storage_service",
        lambda _bucket: _FakeStorage(),
    )
    monkeypatch.setattr(
        service.settings,
        "frontend_base_url",
        "https://app.aveli.test/ignored-path",
    )


async def test_social_preview_route_returns_clean_key_art_html(
    async_client,
    monkeypatch,
) -> None:
    _patch_preview_dependencies(monkeypatch, _social_preview_row())

    response = await async_client.get(
        f"/api/social-previews/offers/{OFFER_ID}?offer_link=opaque-share-token"
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert 'property="og:image"' in html
    assert "special-offer-key-art" in html
    assert "special-offers" not in html
    assert f'property="og:url" content="https://app.aveli.test/offers/{OFFER_ID}"' in html
    assert f'rel="canonical" href="https://app.aveli.test/offers/{OFFER_ID}"' in html
    assert "offer_link" not in html
    assert "opaque-share-token" not in html
    assert 'name="twitter:card" content="summary_large_image"' in html
    assert 'property="og:image:width" content="1536"' in html
    assert 'property="og:image:height" content="1024"' in html


async def test_social_preview_rejects_composite_image_path(
    async_client,
    monkeypatch,
) -> None:
    _patch_preview_dependencies(
        monkeypatch,
        _social_preview_row(
            source_path=(
                "media/derived/special-offers/"
                f"{OFFER_ID}/state-hash/composite.jpg"
            )
        ),
    )

    response = await async_client.get(f"/api/social-previews/offers/{OFFER_ID}")

    assert response.status_code == 200, response.text
    html = response.text
    assert 'property="og:image"' in html
    assert "special-offers" not in html
    assert "special-offer-key-art" not in html
    assert "https://app.aveli.test/social/aveli-offer-fallback.jpg" in html


async def test_social_preview_missing_clean_key_art_uses_static_fallback(
    async_client,
    monkeypatch,
) -> None:
    _patch_preview_dependencies(
        monkeypatch,
        _social_preview_row(source_path=None, source_format=None),
    )

    response = await async_client.get(f"/api/social-previews/offers/{OFFER_ID}")

    assert response.status_code == 200, response.text
    html = response.text
    assert "https://app.aveli.test/social/aveli-offer-fallback.jpg" in html
    assert 'property="og:image:width" content="1200"' in html
    assert 'property="og:image:height" content="630"' in html
    assert "special-offers" not in html


async def test_social_preview_html_escapes_metadata_and_omits_private_fields(
    async_client,
    monkeypatch,
) -> None:
    _patch_preview_dependencies(
        monkeypatch,
        _social_preview_row(
            package_description='Practice <softly> & "with care".',
        ),
    )

    response = await async_client.get(f"/api/social-previews/offers/{OFFER_ID}")

    assert response.status_code == 200, response.text
    html = response.text
    assert "Offer &lt;Title&gt; &amp; &quot;Glow&quot;" in html
    assert "Practice &lt;softly&gt; &amp; &quot;with care&quot;." in html
    for private_value in (
        PRIVATE_TEACHER_ID,
        "private-user-id",
        "private-campaign",
        "private-referrer",
        "private-token-hash",
    ):
        assert private_value not in html


async def test_social_preview_unknown_public_offer_returns_not_found(
    async_client,
    monkeypatch,
) -> None:
    _patch_preview_dependencies(monkeypatch, None)

    response = await async_client.get(f"/api/social-previews/offers/{OFFER_ID}")

    assert response.status_code == 404
    assert response.json()["detail"] == {
        "error_code": "special_offer_social_preview_not_found"
    }
