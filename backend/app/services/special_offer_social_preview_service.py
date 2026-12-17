from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from html import escape
import re
from typing import Any, AsyncIterator, Mapping
from urllib.parse import quote, urlsplit, urlunsplit
from uuid import UUID

from psycopg import Error as PsycopgError

from ..config import settings
from ..repositories import special_offer_social_preview as social_preview_repo
from . import storage_service


FALLBACK_IMAGE_PATH = "/social/aveli-offer-fallback.jpg"
FALLBACK_IMAGE_WIDTH = 1200
FALLBACK_IMAGE_HEIGHT = 630
DEFAULT_KEY_ART_WIDTH = 1536
DEFAULT_KEY_ART_HEIGHT = 1024
SOCIAL_PREVIEW_CACHE_CONTROL = "public, max-age=300, stale-while-revalidate=86400"
_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"
_WHITESPACE_RE = re.compile(r"\s+")


class SpecialOfferSocialPreviewError(Exception):
    def __init__(self, error_code: str, *, status_code: int = 400) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class SocialPreviewImage:
    url: str
    width: int
    height: int
    source: str


@dataclass(frozen=True, slots=True)
class SpecialOfferSocialPreviewMetadata:
    title: str
    description: str
    image: SocialPreviewImage
    canonical_url: str


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    connection = getattr(db, "connection", None)
    if callable(connection):
        async with connection() as conn:
            yield conn
        return
    yield db


async def build_special_offer_social_preview_html(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> str:
    metadata = await read_special_offer_social_preview_metadata(
        db,
        special_offer_id=special_offer_id,
    )
    return render_social_preview_html(metadata)


async def read_special_offer_social_preview_metadata(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> SpecialOfferSocialPreviewMetadata:
    normalized_special_offer_id = str(special_offer_id).strip()
    if not normalized_special_offer_id:
        raise SpecialOfferSocialPreviewError(
            "special_offer_social_preview_invalid_id",
            status_code=400,
        )

    try:
        async with _connection_scope(db) as conn:
            row = await social_preview_repo.get_public_offer_social_preview_row(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
    except PsycopgError as exc:
        raise SpecialOfferSocialPreviewError(
            "special_offer_social_preview_unavailable",
            status_code=503,
        ) from exc

    if row is None:
        raise SpecialOfferSocialPreviewError(
            "special_offer_social_preview_not_found",
            status_code=404,
        )

    canonical_url = canonical_offer_url(normalized_special_offer_id)
    return SpecialOfferSocialPreviewMetadata(
        title=_metadata_title(row),
        description=_metadata_description(row),
        image=_resolve_social_preview_image(row),
        canonical_url=canonical_url,
    )


def render_social_preview_html(
    metadata: SpecialOfferSocialPreviewMetadata,
) -> str:
    title = _attr(metadata.title)
    description = _attr(metadata.description)
    image_url = _attr(metadata.image.url)
    canonical_url = _attr(metadata.canonical_url)
    image_width = str(metadata.image.width)
    image_height = str(metadata.image.height)
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="sv">',
            "<head>",
            '  <meta charset="utf-8">',
            '  <meta name="viewport" content="width=device-width, initial-scale=1">',
            f"  <title>{_text(metadata.title)}</title>",
            f'  <link rel="canonical" href="{canonical_url}">',
            f'  <meta property="og:title" content="{title}">',
            f'  <meta property="og:description" content="{description}">',
            f'  <meta property="og:image" content="{image_url}">',
            f'  <meta property="og:image:width" content="{image_width}">',
            f'  <meta property="og:image:height" content="{image_height}">',
            f'  <meta property="og:url" content="{canonical_url}">',
            '  <meta property="og:type" content="website">',
            '  <meta name="twitter:card" content="summary_large_image">',
            f'  <meta name="twitter:title" content="{title}">',
            f'  <meta name="twitter:description" content="{description}">',
            f'  <meta name="twitter:image" content="{image_url}">',
            "</head>",
            "<body>",
            f'  <a href="{canonical_url}">{_text(metadata.title)}</a>',
            "</body>",
            "</html>",
            "",
        ]
    )


def social_preview_response_headers() -> dict[str, str]:
    return {
        "Cache-Control": SOCIAL_PREVIEW_CACHE_CONTROL,
        "X-Content-Type-Options": "nosniff",
    }


def canonical_offer_url(special_offer_id: str) -> str:
    return (
        f"{_public_frontend_origin()}/offers/"
        f"{quote(str(special_offer_id).strip(), safe='')}"
    )


def fallback_image_url() -> str:
    return f"{_public_frontend_origin()}{FALLBACK_IMAGE_PATH}"


def _public_frontend_origin() -> str:
    raw = str(settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).strip()
    parsed = urlsplit(raw)
    if not parsed.scheme or not parsed.netloc:
        parsed = urlsplit(_DEFAULT_FRONTEND_BASE_URL)
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")


def _metadata_title(row: Mapping[str, Any]) -> str:
    return _normalized_text(row.get("product_title")) or "Aveli Special Offer"


def _metadata_description(row: Mapping[str, Any]) -> str:
    return (
        _normalized_text(row.get("package_description"))
        or _normalized_text(row.get("product_description"))
        or _normalized_text(row.get("product_tagline"))
        or "A curated Aveli learning package."
    )


def _resolve_social_preview_image(row: Mapping[str, Any]) -> SocialPreviewImage:
    path = _normalized_path(row.get("source_media_playback_object_path"))
    playback_format = _normalized_text(row.get("source_media_playback_format"))
    generation_id = _normalized_text(row.get("key_art_generation_id"))
    if (
        path is not None
        and generation_id is not None
        and playback_format == "jpg"
        and _is_clean_key_art_path(path)
    ):
        try:
            public_url = storage_service.get_storage_service(
                settings.media_public_bucket
            ).public_url(path)
        except Exception:
            public_url = None
        if _normalized_text(public_url):
            width, height = _key_art_dimensions(row.get("key_art_output_size"))
            return SocialPreviewImage(
                url=str(public_url),
                width=width,
                height=height,
                source="clean_key_art",
            )

    return SocialPreviewImage(
        url=fallback_image_url(),
        width=FALLBACK_IMAGE_WIDTH,
        height=FALLBACK_IMAGE_HEIGHT,
        source="fallback",
    )


def _is_clean_key_art_path(path: str) -> bool:
    normalized = path.strip().lower()
    return "special-offer-key-art" in normalized and "special-offers" not in normalized


def _key_art_dimensions(value: Any) -> tuple[int, int]:
    normalized = str(value or "").strip().lower()
    if "x" in normalized:
        raw_width, raw_height = normalized.split("x", 1)
        try:
            width = int(raw_width)
            height = int(raw_height)
        except ValueError:
            width = height = 0
        if width > 0 and height > 0:
            return width, height
    return DEFAULT_KEY_ART_WIDTH, DEFAULT_KEY_ART_HEIGHT


def _normalized_text(value: Any, *, max_length: int = 300) -> str | None:
    text = _WHITESPACE_RE.sub(" ", str(value or "")).strip()
    if not text:
        return None
    if len(text) <= max_length:
        return text
    return text[: max_length - 1].rstrip() + "..."


def _normalized_path(value: Any) -> str | None:
    text = str(value or "").strip().lstrip("/")
    return text or None


def _attr(value: str) -> str:
    return escape(value, quote=True)


def _text(value: str) -> str:
    return escape(value, quote=False)


__all__ = [
    "FALLBACK_IMAGE_PATH",
    "SpecialOfferSocialPreviewError",
    "SpecialOfferSocialPreviewMetadata",
    "build_special_offer_social_preview_html",
    "canonical_offer_url",
    "fallback_image_url",
    "read_special_offer_social_preview_metadata",
    "render_social_preview_html",
    "social_preview_response_headers",
]
