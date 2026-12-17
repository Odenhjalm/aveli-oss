from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import logging
from pathlib import Path
from typing import Any, Mapping, NoReturn, Sequence

try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
except ImportError as exc:  # pragma: no cover - exercised via explicit guard
    Image = None
    ImageDraw = None
    ImageFilter = None
    ImageFont = None
    ImageOps = None
    _PIL_IMPORT_ERROR: ImportError | None = exc
else:
    _PIL_IMPORT_ERROR = None

from . import special_offer_observability
from .special_offer_readiness_projection_service import format_special_offer_price
from .special_offers_service import SpecialOfferDomainError

logger = logging.getLogger(__name__)

_CANVAS_WIDTH = 1600
_CANVAS_HEIGHT = 1000
_CANVAS_SIZE = (_CANVAS_WIDTH, _CANVAS_HEIGHT)
_BACKGROUND_TOP = (239, 255, 251)
_BACKGROUND_MID = (164, 235, 246)
_BACKGROUND_BOTTOM = (200, 166, 238)
_BACKGROUND_SIDE_WASH_LEFT = (178, 255, 250, 78)
_BACKGROUND_SIDE_WASH_RIGHT = (220, 188, 255, 58)
_OUTER_SAFE_MARGIN = 56
_ART_MARGIN = 72
_ART_BOX = (_ART_MARGIN, _ART_MARGIN, _CANVAS_WIDTH - _ART_MARGIN, 928)
_CARD_RADIUS = 54
_CARD_BORDER_WIDTH = 2
_CARD_BORDER_FILL = (255, 255, 255, 116)
_SUPPORT_CARD_BORDER_FILL = (255, 255, 255, 30)
_CARD_SHADOW_FILL = (107, 221, 236, 42)
_SUPPORT_CARD_SHADOW_FILL = (93, 226, 239, 30)
_CARD_ATMOSPHERE_FILL = (186, 255, 250, 18)
_HERO_CARD_BOTTOM_DIM = (96, 76, 118, 20)
_SUPPORT_CARD_BOTTOM_DIM = (70, 70, 128, 16)
_SUPPORT_PANEL_IMAGE_OPACITY = 0.98
_SUPPORT_PANEL_EDGE_FADE = 24
_ART_TOP_SCRIM = (255, 255, 255, 30)
_ART_BOTTOM_SCRIM = (255, 244, 222, 86)
_COPY_VEIL_BOX = (72, 72, 724, 928)
_COPY_VEIL_TOP_FILL = (255, 250, 232, 118)
_COPY_VEIL_BOTTOM_FILL = (229, 248, 255, 148)
_COPY_VEIL_BORDER_FILL = (255, 255, 255, 112)
_PRICE_SAFE_ZONE = (32, 636, 960, 928)
_PRICE_BAND_BOX = (152, 694, 850, 870)
_PRICE_ART_BOTTOM_SAFE_MARGIN = 12
_PRICE_BAND_RADIUS = 68
_PRICE_BAND_GLOW_PAD_X = 56
_PRICE_BAND_GLOW_PAD_Y = 46
_PRICE_BAND_SHADOW_OFFSET_X = 10
_PRICE_BAND_SHADOW_OFFSET_Y = 12
_PRICE_RIBBON_FOLD_WIDTH = 40
_PRICE_RIBBON_FOLD_FILL = (64, 72, 190, 166)
_PRICE_RIBBON_FOLD_SHADOW_FILL = (50, 62, 154, 62)
_PRICE_RIBBON_FOLD_HIGHLIGHT_FILL = (255, 255, 255, 54)
_PRICE_GRADIENT_START = (255, 220, 142, 242)
_PRICE_GRADIENT_MID = (118, 232, 238, 242)
_PRICE_GRADIENT_END = (144, 92, 232, 242)
_PRICE_BAND_BORDER_FILL = (255, 255, 255, 150)
_PRICE_BAND_GLOW_FILL = (122, 250, 246, 78)
_PRICE_BAND_BLOOM_FILL = (206, 150, 255, 48)
_PRICE_BAND_SHADOW_FILL = (59, 77, 170, 48)
_PRICE_BAND_SHINE_FILL = (255, 255, 255, 58)
_PRICE_BAND_EDGE_FILL = (255, 255, 255, 78)
_PRICE_TEXT_HORIZONTAL_PADDING = 88
_PRICE_TEXT_VERTICAL_PADDING = 38
_BRAND_SIGNATURE_BOX = (118, 110, 610, 306)
_BRAND_SIGNATURE_LOGO_OPACITY = 250
_BRAND_SIGNATURE_GLOW_FILL = (148, 255, 249, 118)
_BRAND_SIGNATURE_PURPLE_GLOW_FILL = (215, 164, 255, 82)
_BRAND_SIGNATURE_GLOW_PAD = 54
_BRAND_SIGNATURE_GLOW_BLUR = 36
_BRAND_WORDMARK_TEXT = "Aveli"
_BRAND_WORDMARK_FONT_SIZE = 58
_BRAND_WORDMARK_FILL = (126, 120, 255, 242)
_BRAND_WORDMARK_STROKE_FILL = (255, 255, 255, 188)
_HERO_CYAN_GLOW_FILL = (160, 255, 248, 66)
_HERO_LILAC_GLOW_FILL = (224, 174, 255, 58)
_HERO_WARM_GLOW_FILL = (255, 210, 132, 58)
_HERO_GLASS_TOP_FILL = (255, 255, 255, 34)
_HERO_GLASS_BOTTOM_FILL = (255, 238, 206, 58)
_SUPPORT_PANEL_GLOW_FILL = (148, 252, 248, 66)
_SUPPORT_PANEL_LILAC_GLOW_FILL = (218, 164, 255, 52)
_HERO_FOCUS_BOX = (470, 82, 1126, 926)
_HERO_FOCUS_EDGE_FADE = 72
_HERO_FOCUS_OPACITY = 0.70
_HERO_SHARPNESS = 1.18
_HERO_CONTRAST = 1.08
_HERO_COLOR = 1.08
_SUPPORT_SHARPNESS = 1.12
_SUPPORT_CONTRAST = 1.08
_SUPPORT_COLOR = 1.12
_PRICE_FONT_SIZE = 150
_PRICE_MIN_FONT_SIZE = 98
_TITLE_FONT_SIZE = 82
_TITLE_MIN_FONT_SIZE = 44
_TAGLINE_FONT_SIZE = 35
_TAGLINE_MIN_FONT_SIZE = 24
_TEXT_STROKE_WIDTH = 2
_TAGLINE_STROKE_WIDTH = 1
_PRICE_STROKE_WIDTH = 4
_PRICE_FILL = (255, 255, 255, 255)
_PRICE_STROKE_FILL = (8, 12, 28, 220)
_TEXT_FILL = (82, 48, 24, 252)
_TAGLINE_FILL = (100, 72, 42, 248)
_TEXT_STROKE_FILL = (255, 255, 255, 230)
_TITLE_PADDING_X = 24
_TITLE_PADDING_Y = 22
_TITLE_LINE_GAP = 8
_TAGLINE_GAP = 14
_JPEG_QUALITY = 90
_JPEG_SUBSAMPLING = 0
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ASSETS_ROOT = _REPO_ROOT / "backend" / "assets"
_COMPOSITION_FONTS_ROOT = _ASSETS_ROOT / "fonts"
_LOGO_PATH = _ASSETS_ROOT / "loggo_clean.png"
_FONT_PATH = _COMPOSITION_FONTS_ROOT / "NotoSans-Bold.ttf"
_ASSET_UNAVAILABLE_ERROR_CODE = "special_offer_domain_unavailable"


Box = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class SpecialOfferCompositionSource:
    image_bytes: bytes
    course_id: str
    selected_position: int
    group_position: int


@dataclass(frozen=True, slots=True)
class SpecialOfferCompositionLayout:
    hero_box: Box
    support_boxes: tuple[Box, ...]
    price_band_box: Box
    price_safe_box: Box
    brand_signature_box: Box
    title_safe_box: Box


@dataclass(frozen=True, slots=True)
class _PlannedTextRun:
    text: str
    font: ImageFont.FreeTypeFont
    position: tuple[int, int]
    fill: tuple[int, int, int, int]
    stroke_width: int
    stroke_fill: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class _TitleTaglineTextPlan:
    runs: tuple[_PlannedTextRun, ...]
    bounds: Box | None


@dataclass(frozen=True, slots=True)
class _PriceTextPlan:
    text: str
    font: ImageFont.FreeTypeFont
    position: tuple[int, int]
    bounds: Box


async def compose_special_offer_image(
    *,
    sources: Sequence[SpecialOfferCompositionSource | Mapping[str, Any]],
    price_amount_cents: int,
    price_currency: str = "sek",
    product_title: str,
    product_tagline: str | None = None,
    special_offer_id: str | None = None,
) -> bytes:
    _require_pillow_runtime()
    normalized_sources = _require_composition_sources(sources)
    resolved_price_amount_cents = _require_price_amount(price_amount_cents)
    normalized_title = _require_product_title(product_title)
    normalized_tagline = _normalize_optional_text(product_tagline)
    visual_sources = _ordered_visual_sources(normalized_sources)
    layout = _layout_template(len(visual_sources))

    base_image = _create_background()
    try:
        _draw_card_surface(base_image=base_image, box=_ART_BOX)
        hero_source = visual_sources[0]
        hero_image = _cover_crop_source_image(
            image_bytes=hero_source.image_bytes,
            target_size=_box_size(layout.hero_box),
        )
        try:
            _paste_hero_cover(
                base_image=base_image,
                card_image=hero_image,
                box=layout.hero_box,
            )
            _paste_hero_focus(
                base_image=base_image,
                card_image=hero_image,
                box=_HERO_FOCUS_BOX,
            )
        finally:
            hero_image.close()

        for source, support_box in zip(
            visual_sources[1:],
            layout.support_boxes,
            strict=True,
        ):
            normalized_image = _cover_crop_source_image(
                image_bytes=source.image_bytes,
                target_size=_box_size(support_box),
            )
            try:
                _paste_support_panel(
                    base_image=base_image,
                    card_image=normalized_image,
                    box=support_box,
                )
            finally:
                normalized_image.close()

        composed_image = _apply_overlays(
            base_image=base_image,
            price_amount_cents=resolved_price_amount_cents,
            price_currency=price_currency,
            product_title=normalized_title,
            product_tagline=normalized_tagline,
            layout=layout,
            special_offer_id=special_offer_id,
        )
        try:
            output = BytesIO()
            composed_image.save(
                output,
                format="JPEG",
                quality=_JPEG_QUALITY,
                subsampling=_JPEG_SUBSAMPLING,
                progressive=False,
                optimize=False,
            )
            return output.getvalue()
        finally:
            composed_image.close()
    finally:
        base_image.close()


def special_offer_composition_asset_manifest() -> dict[str, str]:
    return {
        "logo": str(_LOGO_PATH),
        "price_font": str(_FONT_PATH),
    }


def validate_special_offer_composition_assets(
    *, special_offer_id: str | None = None
) -> None:
    _require_pillow_runtime()
    logo = _load_logo(special_offer_id=special_offer_id)
    try:
        _load_price_font(special_offer_id=special_offer_id)
    finally:
        logo.close()


def _require_composition_sources(
    sources: Sequence[SpecialOfferCompositionSource | Mapping[str, Any]],
) -> list[SpecialOfferCompositionSource]:
    if isinstance(sources, (bytes, str)) or len(sources) < 1 or len(sources) > 5:
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_count",
            status_code=400,
        )

    normalized_sources: list[SpecialOfferCompositionSource] = []
    for item in sources:
        normalized_sources.append(_normalize_composition_source(item))
    return normalized_sources


def _normalize_composition_source(
    item: SpecialOfferCompositionSource | Mapping[str, Any],
) -> SpecialOfferCompositionSource:
    if isinstance(item, SpecialOfferCompositionSource):
        image_bytes = item.image_bytes
        course_id = item.course_id
        selected_position = item.selected_position
        group_position = item.group_position
    elif isinstance(item, Mapping):
        image_bytes = item.get("image_bytes")
        course_id = item.get("course_id")
        selected_position = item.get("selected_position")
        group_position = item.get("group_position")
    else:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )

    if not isinstance(image_bytes, bytes) or not image_bytes:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    normalized_course_id = str(course_id or "").strip()
    if not normalized_course_id:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    normalized_selected_position = _normalize_selected_position(selected_position)
    normalized_group_position = _normalize_group_position(group_position)
    return SpecialOfferCompositionSource(
        image_bytes=image_bytes,
        course_id=normalized_course_id,
        selected_position=normalized_selected_position,
        group_position=normalized_group_position,
    )


def _normalize_selected_position(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    return value


def _normalize_group_position(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_group_position",
            status_code=400,
        )
    return value


def _require_product_title(value: Any) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise SpecialOfferDomainError("product_title_required", status_code=409)
    return normalized


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _require_pillow_runtime() -> None:
    if _PIL_IMPORT_ERROR is None:
        return
    raise SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    ) from _PIL_IMPORT_ERROR


def _require_price_amount(price_amount_cents: int) -> int:
    if isinstance(price_amount_cents, bool) or not isinstance(price_amount_cents, int):
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if price_amount_cents <= 0:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    return price_amount_cents


def _cover_crop_source_image(
    *, image_bytes: bytes, target_size: tuple[int, int]
) -> Image.Image:
    try:
        with Image.open(BytesIO(image_bytes)) as raw_image:
            rgb_image = raw_image.convert("RGB")
            centering = _cover_crop_centering(
                source_size=rgb_image.size,
                target_size=target_size,
            )
            try:
                return ImageOps.fit(
                    rgb_image,
                    target_size,
                    method=Image.Resampling.LANCZOS,
                    centering=centering,
                )
            finally:
                rgb_image.close()
    except OSError as exc:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        ) from exc


def _cover_crop_centering(
    *,
    source_size: tuple[int, int],
    target_size: tuple[int, int],
) -> tuple[float, float]:
    source_width, source_height = source_size
    target_width, target_height = target_size
    if (
        source_width <= 0
        or source_height <= 0
        or target_width <= 0
        or target_height <= 0
    ):
        return (0.5, 0.5)

    source_aspect = source_width / source_height
    target_aspect = target_width / target_height
    if source_aspect < target_aspect * 0.78:
        return (0.5, 0.43)
    if source_aspect < target_aspect:
        return (0.5, 0.46)
    return (0.5, 0.5)


def _draw_card_surface(*, base_image: Image.Image, box: Box) -> None:
    left, top, right, bottom = box
    draw = ImageDraw.Draw(base_image, "RGBA")
    shadow_offset = 14
    draw.rounded_rectangle(
        (
            left + shadow_offset,
            top + shadow_offset,
            right + shadow_offset,
            bottom + shadow_offset,
        ),
        radius=_CARD_RADIUS + 10,
        fill=_CARD_SHADOW_FILL,
    )
    draw.rounded_rectangle(
        box,
        radius=_CARD_RADIUS,
        fill=(237, 255, 253, 54),
        outline=_CARD_BORDER_FILL,
        width=_CARD_BORDER_WIDTH,
    )


def _paste_hero_cover(
    *,
    base_image: Image.Image,
    card_image: Image.Image,
    box: Box,
) -> None:
    left, top, right, bottom = box
    width, height = _box_size(box)
    radius = min(_CARD_RADIUS, width // 5, height // 5)
    card_rgba = card_image.convert("RGBA")
    mask = (
        _rounded_rect_mask(width=width, height=height, radius=radius)
        if box == _ART_BOX
        else _rounded_top_mask(width=width, height=height, radius=radius)
    )
    try:
        polished_card = _apply_card_image_polish(card_rgba, is_hero=True)
        try:
            polished_rgb = polished_card.convert("RGB")
            try:
                base_image.paste(polished_rgb, (left, top), mask)
            finally:
                polished_rgb.close()
        finally:
            polished_card.close()
    finally:
        card_rgba.close()
        mask.close()


def _paste_hero_focus(
    *,
    base_image: Image.Image,
    card_image: Image.Image,
    box: Box,
) -> None:
    left, top, right, bottom = box
    width, height = _box_size(box)
    card_rgba = card_image.convert("RGBA")
    try:
        focus = ImageOps.fit(
            card_rgba,
            (width, height),
            method=Image.Resampling.LANCZOS,
            centering=(0.54, 0.47),
        )
        try:
            polished_focus = _apply_card_image_polish(focus, is_hero=True)
            try:
                mask = _soft_rounded_panel_mask(
                    width=width,
                    height=height,
                    radius=min(_CARD_RADIUS + 16, width // 4, height // 4),
                    edge_fade=_HERO_FOCUS_EDGE_FADE,
                )
                try:
                    focus_mask = mask.point(
                        lambda value: int(value * _HERO_FOCUS_OPACITY)
                    )
                    try:
                        polished_rgb = polished_focus.convert("RGB")
                        try:
                            base_image.paste(
                                polished_rgb,
                                (left, top),
                                focus_mask,
                            )
                        finally:
                            polished_rgb.close()
                    finally:
                        focus_mask.close()
                finally:
                    mask.close()
            finally:
                polished_focus.close()
        finally:
            focus.close()
    finally:
        card_rgba.close()


def _paste_support_panel(
    *,
    base_image: Image.Image,
    card_image: Image.Image,
    box: Box,
) -> None:
    left, top, right, bottom = box
    width, height = _box_size(box)
    radius = min(_CARD_RADIUS - 10, width // 5, height // 5)
    draw = ImageDraw.Draw(base_image, "RGBA")
    draw.rounded_rectangle(
        (left + 6, top + 8, right + 6, bottom + 8),
        radius=radius,
        fill=_SUPPORT_CARD_SHADOW_FILL,
    )

    card_rgba = card_image.convert("RGBA")
    mask = _soft_rounded_panel_mask(
        width=width,
        height=height,
        radius=radius,
        edge_fade=_SUPPORT_PANEL_EDGE_FADE,
    )
    panel_mask = None
    try:
        panel_mask = mask.point(
            lambda value: int(value * _SUPPORT_PANEL_IMAGE_OPACITY)
        )
        polished_card = _apply_card_image_polish(card_rgba, is_hero=False)
        try:
            polished_rgb = polished_card.convert("RGB")
            try:
                base_image.paste(
                    polished_rgb,
                    (left, top),
                    panel_mask,
                )
            finally:
                polished_rgb.close()
        finally:
            polished_card.close()
    finally:
        card_rgba.close()
        if panel_mask is not None:
            panel_mask.close()
        mask.close()

    draw.rounded_rectangle(
        box,
        radius=radius,
        outline=_SUPPORT_CARD_BORDER_FILL,
        width=1,
    )


def _rounded_top_mask(*, width: int, height: int, radius: int) -> Image.Image:
    mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle(
        (0, 0, width, height + radius),
        radius=radius,
        fill=255,
    )
    return mask


def _rounded_rect_mask(*, width: int, height: int, radius: int) -> Image.Image:
    mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle((0, 0, width, height), radius=radius, fill=255)
    return mask


def _soft_rounded_panel_mask(
    *,
    width: int,
    height: int,
    radius: int,
    edge_fade: int,
) -> Image.Image:
    inset = max(edge_fade, 1)
    mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle(
        (inset, inset, width - inset, height - inset),
        radius=max(radius - inset, 1),
        fill=255,
    )
    return mask.filter(ImageFilter.GaussianBlur(edge_fade))


def _apply_card_image_polish(card: Image.Image, *, is_hero: bool) -> Image.Image:
    width, height = card.size
    polished = ImageEnhance.Sharpness(card).enhance(
        _HERO_SHARPNESS if is_hero else _SUPPORT_SHARPNESS
    )
    try:
        color_polished = ImageEnhance.Color(polished).enhance(
            _HERO_COLOR if is_hero else _SUPPORT_COLOR
        )
    finally:
        polished.close()
    try:
        contrast_polished = ImageEnhance.Contrast(color_polished).enhance(
            _HERO_CONTRAST if is_hero else _SUPPORT_CONTRAST
        )
    finally:
        color_polished.close()
    overlay = Image.new("RGBA", card.size, (0, 0, 0, 0))
    top_height = max(int(height * (0.22 if is_hero else 0.18)), 1)
    bottom_height = max(int(height * (0.26 if is_hero else 0.22)), 1)
    bottom_color = _HERO_CARD_BOTTOM_DIM if is_hero else _SUPPORT_CARD_BOTTOM_DIM

    atmosphere_fill = (
        (*_CARD_ATMOSPHERE_FILL[:3], 8)
        if is_hero
        else (*_CARD_ATMOSPHERE_FILL[:3], 6)
    )
    atmosphere = Image.new("RGBA", card.size, atmosphere_fill)
    try:
        overlay.alpha_composite(atmosphere, dest=(0, 0))
    finally:
        atmosphere.close()
    _draw_vertical_alpha_gradient(
        overlay,
        box=(0, 0, width, top_height),
        start_color=(255, 255, 255, 18 if is_hero else 10),
        end_color=(255, 255, 255, 0),
    )
    _draw_vertical_alpha_gradient(
        overlay,
        box=(0, height - bottom_height, width, height),
        start_color=(bottom_color[0], bottom_color[1], bottom_color[2], 0),
        end_color=bottom_color,
    )
    try:
        return Image.alpha_composite(contrast_polished, overlay)
    finally:
        contrast_polished.close()
        overlay.close()


def _ordered_visual_sources(
    sources: Sequence[SpecialOfferCompositionSource],
) -> list[SpecialOfferCompositionSource]:
    return sorted(
        sources,
        key=lambda source: (
            -source.group_position,
            source.selected_position,
            source.course_id,
        ),
    )


def _layout_template(source_count: int) -> SpecialOfferCompositionLayout:
    left, top, right, bottom = _ART_BOX
    hero_box = (left, top, right, bottom)

    if source_count == 1:
        support_boxes: tuple[Box, ...] = ()
    elif source_count == 2:
        support_boxes = ((1008, 206, 1490, 766),)
    elif source_count == 3:
        support_boxes = (
            (1000, 104, 1490, 454),
            (1000, 424, 1490, 842),
        )
    elif source_count == 4:
        support_boxes = (
            (1000, 104, 1490, 360),
            (1000, 344, 1490, 600),
            (1000, 584, 1490, 852),
        )
    elif source_count == 5:
        support_boxes = (
            (984, 100, 1490, 318),
            (984, 300, 1232, 558),
            (1242, 300, 1490, 558),
            (984, 540, 1490, 848),
        )
    else:
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_count",
            status_code=400,
        )

    return SpecialOfferCompositionLayout(
        hero_box=hero_box,
        support_boxes=support_boxes,
        price_band_box=_price_band_box(),
        price_safe_box=_PRICE_SAFE_ZONE,
        brand_signature_box=_brand_signature_box(),
        title_safe_box=_title_safe_box(),
    )


def _apply_overlays(
    *,
    base_image: Image.Image,
    price_amount_cents: int,
    price_currency: str,
    product_title: str,
    product_tagline: str | None,
    layout: SpecialOfferCompositionLayout,
    special_offer_id: str | None,
) -> Image.Image:
    stage = "overlay_render_started"
    _log_composition_stage(stage, special_offer_id=special_offer_id)
    base_rgba = None
    overlay = None
    try:
        base_rgba = base_image.convert("RGBA")
        overlay = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
        _draw_art_readability_scrims(overlay=overlay, art_box=_ART_BOX)
        _draw_atmospheric_glows(overlay=overlay, layout=layout)
        _draw_hero_cinematic_lighting(overlay=overlay, layout=layout)
        _draw_copy_veil(overlay=overlay, box=_COPY_VEIL_BOX)
        _draw_brand_signature(
            overlay=overlay,
            box=layout.brand_signature_box,
            special_offer_id=special_offer_id,
        )
        _draw_title_tagline(
            overlay=overlay,
            product_title=product_title,
            product_tagline=product_tagline,
            safe_box=layout.title_safe_box,
            special_offer_id=special_offer_id,
        )
        draw = ImageDraw.Draw(overlay, "RGBA")
        _draw_price_band(overlay=overlay, box=layout.price_band_box)
        _draw_price(
            draw=draw,
            price_amount_cents=price_amount_cents,
            price_currency=price_currency,
            box=layout.price_band_box,
            special_offer_id=special_offer_id,
        )
        _draw_card_surface_border(overlay=overlay, box=_ART_BOX)
        composed = Image.alpha_composite(base_rgba, overlay)
        return composed.convert("RGB")
    except Exception as exc:
        _annotate_exception_stage(exc, stage)
        _log_composition_exception(
            special_offer_id=special_offer_id,
            stage=_failure_stage(exc, default=stage),
            error_code=_error_code(exc),
            status_code=_status_code(exc),
            exc=exc,
        )
        raise
    finally:
        if overlay is not None:
            overlay.close()
        if base_rgba is not None:
            base_rgba.close()


def _create_background() -> Image.Image:
    image = Image.new("RGB", _CANVAS_SIZE, _BACKGROUND_TOP)
    draw = ImageDraw.Draw(image)
    for y in range(_CANVAS_HEIGHT):
        ratio = y / max(_CANVAS_HEIGHT - 1, 1)
        color = _background_gradient_color(ratio)
        draw.line((0, y, _CANVAS_WIDTH, y), fill=color)
    wash = Image.new("RGBA", _CANVAS_SIZE, (0, 0, 0, 0))
    base_rgba = None
    try:
        wash_draw = ImageDraw.Draw(wash, "RGBA")
        for x in range(_CANVAS_WIDTH):
            ratio = x / max(_CANVAS_WIDTH - 1, 1)
            color = _interpolate_color(
                _BACKGROUND_SIDE_WASH_LEFT,
                _BACKGROUND_SIDE_WASH_RIGHT,
                ratio,
            )
            wash_draw.line((x, 0, x, _CANVAS_HEIGHT), fill=color)
        base_rgba = image.convert("RGBA")
        composed_rgba = Image.alpha_composite(base_rgba, wash)
        try:
            return composed_rgba.convert("RGB")
        finally:
            composed_rgba.close()
    finally:
        if base_rgba is not None:
            base_rgba.close()
        image.close()
        wash.close()


def _draw_copy_veil(*, overlay: Image.Image, box: Box) -> None:
    left, top, right, bottom = box
    width = right - left
    height = bottom - top
    veil = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    _draw_vertical_alpha_gradient(
        veil,
        box=(0, 0, width, height),
        start_color=_COPY_VEIL_TOP_FILL,
        end_color=_COPY_VEIL_BOTTOM_FILL,
    )
    mask = Image.new("L", (width, height), 0)
    try:
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle(
            (0, 0, width + _CARD_RADIUS, height),
            radius=_CARD_RADIUS,
            fill=255,
        )
        overlay.paste(veil, (left, top), mask)
    finally:
        veil.close()
        mask.close()

    draw = ImageDraw.Draw(overlay, "RGBA")
    draw.line(
        (right, top + 44, right, bottom - 44),
        fill=_COPY_VEIL_BORDER_FILL,
        width=2,
    )


def _draw_card_surface_border(*, overlay: Image.Image, box: Box) -> None:
    draw = ImageDraw.Draw(overlay, "RGBA")
    draw.rounded_rectangle(
        box,
        radius=_CARD_RADIUS,
        outline=_CARD_BORDER_FILL,
        width=_CARD_BORDER_WIDTH,
    )


def _box_size(box: Box) -> tuple[int, int]:
    return (box[2] - box[0], box[3] - box[1])


def _brand_signature_box() -> Box:
    return _BRAND_SIGNATURE_BOX


def _price_band_box() -> Box:
    return _PRICE_BAND_BOX


def _title_safe_box() -> Box:
    return (136, 320, 716, 678)


def _draw_atmospheric_glows(
    *,
    overlay: Image.Image,
    layout: SpecialOfferCompositionLayout,
) -> None:
    hero = layout.hero_box
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(hero[0] + 360, hero[1] - 150, hero[2] - 210, hero[3] + 90),
        fill=(255, 220, 150, 34),
        blur_radius=112,
    )
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(hero[0] + 120, hero[1] + 160, hero[0] + 820, hero[3] + 170),
        fill=(162, 255, 248, 22),
        blur_radius=96,
    )
    price_outer = _price_band_outer_box(layout.price_band_box)
    price_bloom_blur = 24
    _draw_blurred_rounded_box(
        overlay=overlay,
        box=(
            price_outer[0] + price_bloom_blur,
            price_outer[1] + price_bloom_blur,
            price_outer[2] - price_bloom_blur,
            price_outer[3] - price_bloom_blur,
        ),
        radius=_PRICE_BAND_RADIUS + 24,
        fill=_PRICE_BAND_BLOOM_FILL,
        blur_radius=price_bloom_blur,
    )
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            price_outer[0] + 40,
            price_outer[1] - 20,
            price_outer[0] + 500,
            price_outer[3] + 20,
        ),
        fill=(95, 232, 240, 28),
        blur_radius=28,
    )
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            price_outer[2] - 470,
            price_outer[1] - 34,
            price_outer[2] - 40,
            price_outer[3] + 24,
        ),
        fill=(152, 82, 232, 26),
        blur_radius=30,
    )
    if layout.support_boxes:
        support_box = _support_panels_union_box(layout.support_boxes)
        _draw_blurred_ellipse(
            overlay=overlay,
            box=(
                support_box[0] - 120,
                support_box[1] - 100,
                support_box[2] + 120,
                support_box[3] + 100,
            ),
            fill=(107, 236, 240, 20),
            blur_radius=56,
        )
    brand_outer = _brand_signature_outer_box(layout.brand_signature_box)
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            brand_outer[0] + 40,
            brand_outer[1] + 42,
            brand_outer[2] - 64,
            brand_outer[3] - 42,
        ),
        fill=_BRAND_SIGNATURE_PURPLE_GLOW_FILL,
        blur_radius=24,
    )


def _draw_hero_cinematic_lighting(
    *,
    overlay: Image.Image,
    layout: SpecialOfferCompositionLayout,
) -> None:
    hero = layout.hero_box
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            hero[0] - 260,
            hero[1] - 220,
            hero[0] + 620,
            hero[1] + 410,
        ),
        fill=_HERO_CYAN_GLOW_FILL,
        blur_radius=74,
    )
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            hero[2] - 660,
            hero[1] + 120,
            hero[2] + 180,
            hero[3] + 170,
        ),
        fill=_HERO_LILAC_GLOW_FILL,
        blur_radius=88,
    )
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            hero[0] + 420,
            hero[1] - 110,
            hero[2] - 250,
            hero[3] + 120,
        ),
        fill=_HERO_WARM_GLOW_FILL,
        blur_radius=96,
    )
    _draw_hero_glass_fade(overlay=overlay, hero_box=hero)
    for support_box in layout.support_boxes:
        _draw_support_panel_glow(overlay=overlay, box=support_box)


def _draw_hero_glass_fade(*, overlay: Image.Image, hero_box: Box) -> None:
    left, top, right, bottom = hero_box
    width = right - left
    height = bottom - top
    glass = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    top_height = max(height // 3, 1)
    bottom_height = max(height // 3, 1)
    try:
        _draw_vertical_alpha_gradient(
            glass,
            box=(0, 0, width, top_height),
            start_color=_HERO_GLASS_TOP_FILL,
            end_color=(*_HERO_GLASS_TOP_FILL[:3], 0),
        )
        _draw_vertical_alpha_gradient(
            glass,
            box=(0, height - bottom_height, width, height),
            start_color=(*_HERO_GLASS_BOTTOM_FILL[:3], 0),
            end_color=_HERO_GLASS_BOTTOM_FILL,
        )
        mask = (
            _rounded_rect_mask(width=width, height=height, radius=_CARD_RADIUS)
            if hero_box == _ART_BOX
            else _rounded_top_mask(width=width, height=height, radius=_CARD_RADIUS)
        )
        masked = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        try:
            masked.paste(glass, (0, 0), mask)
            overlay.alpha_composite(masked, dest=(left, top))
        finally:
            masked.close()
            mask.close()
    finally:
        glass.close()


def _draw_support_panel_glow(*, overlay: Image.Image, box: Box) -> None:
    left, top, right, bottom = box
    _draw_blurred_rounded_box(
        overlay=overlay,
        box=(left - 34, top - 34, right + 34, bottom + 34),
        radius=_CARD_RADIUS,
        fill=_SUPPORT_PANEL_GLOW_FILL,
        blur_radius=34,
    )
    _draw_blurred_rounded_box(
        overlay=overlay,
        box=(left - 18, top - 18, right + 18, bottom + 18),
        radius=_CARD_RADIUS - 8,
        fill=_SUPPORT_PANEL_LILAC_GLOW_FILL,
        blur_radius=22,
    )


def _support_panels_union_box(support_boxes: Sequence[Box]) -> Box:
    left = min(box[0] for box in support_boxes)
    top = min(box[1] for box in support_boxes)
    right = max(box[2] for box in support_boxes)
    bottom = max(box[3] for box in support_boxes)
    return _clamped_to_box((left, top, right, bottom), _ART_BOX)


def _draw_blurred_rounded_box(
    *,
    overlay: Image.Image,
    box: Box,
    radius: int,
    fill: tuple[int, int, int, int],
    blur_radius: int,
) -> None:
    glow = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    try:
        draw = ImageDraw.Draw(glow, "RGBA")
        draw.rounded_rectangle(
            _clamped_box(box),
            radius=radius,
            fill=fill,
        )
        blurred = glow.filter(ImageFilter.GaussianBlur(blur_radius))
        try:
            overlay.alpha_composite(blurred)
        finally:
            blurred.close()
    finally:
        glow.close()


def _draw_blurred_ellipse(
    *,
    overlay: Image.Image,
    box: Box,
    fill: tuple[int, int, int, int],
    blur_radius: int,
) -> None:
    glow = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    try:
        draw = ImageDraw.Draw(glow, "RGBA")
        draw.ellipse(_clamped_box(box), fill=fill)
        blurred = glow.filter(ImageFilter.GaussianBlur(blur_radius))
        try:
            overlay.alpha_composite(blurred)
        finally:
            blurred.close()
    finally:
        glow.close()


def _draw_brand_signature(
    *,
    overlay: Image.Image,
    box: Box,
    special_offer_id: str | None,
) -> None:
    left, top, right, bottom = box
    height = bottom - top

    brand_outer = _brand_signature_outer_box(box)
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            brand_outer[0] + _BRAND_SIGNATURE_GLOW_BLUR,
            brand_outer[1] + _BRAND_SIGNATURE_GLOW_BLUR,
            brand_outer[2] - _BRAND_SIGNATURE_GLOW_BLUR,
            brand_outer[3] - _BRAND_SIGNATURE_GLOW_BLUR,
        ),
        fill=_BRAND_SIGNATURE_GLOW_FILL,
        blur_radius=_BRAND_SIGNATURE_GLOW_BLUR,
    )
    _draw_blurred_ellipse(
        overlay=overlay,
        box=(
            left + 26,
            top + 34,
            right - 10,
            bottom - 26,
        ),
        fill=_BRAND_SIGNATURE_PURPLE_GLOW_FILL,
        blur_radius=_BRAND_SIGNATURE_GLOW_BLUR + 8,
    )

    logo = _trim_logo_to_visible_bounds(
        _load_logo(special_offer_id=special_offer_id)
    )
    try:
        mark_size = min(height - 16, 184)
        logo.thumbnail((mark_size, mark_size), Image.Resampling.LANCZOS)
        alpha = logo.getchannel("A").point(
            lambda value: int(value * (_BRAND_SIGNATURE_LOGO_OPACITY / 255))
        )
        logo.putalpha(alpha)
        logo_left = left + 8
        logo_top = top + ((height - logo.height) // 2)
        _paste_logo_glow(
            overlay=overlay,
            logo=logo,
            position=(logo_left, logo_top),
            fill=_BRAND_SIGNATURE_GLOW_FILL,
            pad=_BRAND_SIGNATURE_GLOW_PAD,
            blur_radius=_BRAND_SIGNATURE_GLOW_BLUR,
        )
        overlay.paste(logo, (logo_left, logo_top), logo)
        _draw_brand_wordmark(
            overlay=overlay,
            text_left=logo_left + logo.width + 30,
            center_y=top + (height // 2),
            max_right=right,
            special_offer_id=special_offer_id,
        )
    finally:
        logo.close()


def _draw_brand_wordmark(
    *,
    overlay: Image.Image,
    text_left: int,
    center_y: int,
    max_right: int,
    special_offer_id: str | None,
) -> None:
    draw = ImageDraw.Draw(overlay, "RGBA")
    font = _fit_font_to_width(
        draw=draw,
        text=_BRAND_WORDMARK_TEXT,
        max_width=max(max_right - text_left, 1),
        initial_size=_BRAND_WORDMARK_FONT_SIZE,
        min_size=40,
        stroke_width=1,
        special_offer_id=special_offer_id,
    )
    bbox = draw.textbbox(
        (0, 0),
        _BRAND_WORDMARK_TEXT,
        font=font,
        stroke_width=1,
    )
    text_height = bbox[3] - bbox[1]
    draw.text(
        (text_left, center_y - (text_height // 2) - bbox[1]),
        _BRAND_WORDMARK_TEXT,
        font=font,
        fill=_BRAND_WORDMARK_FILL,
        stroke_width=1,
        stroke_fill=_BRAND_WORDMARK_STROKE_FILL,
    )


def _paste_logo_glow(
    *,
    overlay: Image.Image,
    logo: Image.Image,
    position: tuple[int, int],
    fill: tuple[int, int, int, int],
    pad: int,
    blur_radius: int,
) -> None:
    logo_left, logo_top = position
    alpha = logo.getchannel("A").point(lambda value: int(value * (fill[3] / 255)))
    glow_alpha = Image.new("L", (logo.width + (pad * 2), logo.height + (pad * 2)), 0)
    try:
        glow_alpha.paste(alpha, (pad, pad))
        blurred_alpha = glow_alpha.filter(ImageFilter.GaussianBlur(blur_radius))
        try:
            glow = Image.new("RGBA", blurred_alpha.size, (*fill[:3], 0))
            try:
                glow.putalpha(blurred_alpha)
                overlay.alpha_composite(
                    glow,
                    dest=(logo_left - pad, logo_top - pad),
                )
            finally:
                glow.close()
        finally:
            blurred_alpha.close()
    finally:
        glow_alpha.close()
        alpha.close()


def _trim_logo_to_visible_bounds(logo: Image.Image) -> Image.Image:
    bbox = logo.getbbox()
    try:
        if bbox is None:
            return logo.copy()
        return logo.crop(bbox)
    finally:
        logo.close()


def _draw_price_band(*, overlay: Image.Image, box: Box) -> None:
    left, top, right, bottom = box
    width = right - left
    height = bottom - top
    gradient = Image.new("RGBA", (width, height), _PRICE_GRADIENT_START)
    gradient_draw = ImageDraw.Draw(gradient)
    overlay_draw = ImageDraw.Draw(overlay, "RGBA")
    fold_width = _PRICE_RIBBON_FOLD_WIDTH
    fold_inset = max(height // 5, 1)

    overlay_draw.polygon(
        [
            (left - fold_width, top + fold_inset),
            (left + 26, top - 8),
            (left + 38, top + fold_inset),
            (left + 38, bottom - fold_inset),
            (left + 26, bottom + 8),
            (left - fold_width, bottom - fold_inset),
        ],
        fill=_PRICE_RIBBON_FOLD_SHADOW_FILL,
    )
    overlay_draw.polygon(
        [
            (right + fold_width, top + fold_inset),
            (right - 26, top - 8),
            (right - 38, top + fold_inset),
            (right - 38, bottom - fold_inset),
            (right - 26, bottom + 8),
            (right + fold_width, bottom - fold_inset),
        ],
        fill=_PRICE_RIBBON_FOLD_SHADOW_FILL,
    )
    overlay_draw.polygon(
        [
            (left - fold_width + 16, top + fold_inset + 6),
            (left + 30, top + 10),
            (left + 30, bottom - 10),
            (left - fold_width + 16, bottom - fold_inset - 6),
        ],
        fill=_PRICE_RIBBON_FOLD_FILL,
    )
    overlay_draw.polygon(
        [
            (right + fold_width - 16, top + fold_inset + 6),
            (right - 30, top + 10),
            (right - 30, bottom - 10),
            (right + fold_width - 16, bottom - fold_inset - 6),
        ],
        fill=_PRICE_RIBBON_FOLD_FILL,
    )
    overlay_draw.line(
        (left + 34, top + 12, left + 52, bottom - 18),
        fill=_PRICE_RIBBON_FOLD_HIGHLIGHT_FILL,
        width=2,
    )
    overlay_draw.line(
        (right - 34, top + 12, right - 52, bottom - 18),
        fill=_PRICE_RIBBON_FOLD_HIGHLIGHT_FILL,
        width=2,
    )

    overlay_draw.rounded_rectangle(
        _clamped_box(
            (
                left + _PRICE_BAND_SHADOW_OFFSET_X,
                top + _PRICE_BAND_SHADOW_OFFSET_Y,
                right + _PRICE_BAND_SHADOW_OFFSET_X,
                bottom + _PRICE_BAND_SHADOW_OFFSET_Y,
            )
        ),
        radius=_PRICE_BAND_RADIUS + 12,
        fill=_PRICE_BAND_SHADOW_FILL,
    )
    price_glow_outer = _price_band_outer_box(box)
    price_glow_blur = 18
    _draw_blurred_rounded_box(
        overlay=overlay,
        box=(
            price_glow_outer[0] + price_glow_blur,
            price_glow_outer[1] + price_glow_blur,
            price_glow_outer[2] - price_glow_blur,
            price_glow_outer[3] - price_glow_blur,
        ),
        radius=_PRICE_BAND_RADIUS + 22,
        fill=_PRICE_BAND_GLOW_FILL,
        blur_radius=price_glow_blur,
    )

    for x in range(width):
        ratio = x / max(width - 1, 1)
        color = _price_gradient_color(ratio)
        gradient_draw.line((x, 0, x, height), fill=color)

    shine_height = max(height // 3, 1)
    shine_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    try:
        shine_draw = ImageDraw.Draw(shine_layer, "RGBA")
        for y in range(shine_height):
            ratio = y / max(shine_height - 1, 1)
            alpha = int(round(_PRICE_BAND_SHINE_FILL[3] * (1 - ratio)))
            shine_draw.line(
                (0, y, width, y),
                fill=(*_PRICE_BAND_SHINE_FILL[:3], alpha),
            )
        composited_gradient = Image.alpha_composite(gradient, shine_layer)
        gradient.close()
        gradient = composited_gradient
    finally:
        shine_layer.close()

    mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle(
        (0, 0, width, height),
        radius=_PRICE_BAND_RADIUS,
        fill=255,
    )
    try:
        overlay.paste(gradient, (left, top), mask)
        overlay_draw.rounded_rectangle(
            box,
            radius=_PRICE_BAND_RADIUS,
            outline=_PRICE_BAND_BORDER_FILL,
            width=2,
        )
        overlay_draw.line(
            (
                left + 42,
                top + 22,
                right - 42,
                top + 22,
            ),
            fill=_PRICE_BAND_EDGE_FILL,
            width=2,
        )
    finally:
        gradient.close()
        mask.close()


def _price_band_outer_box(box: Box) -> Box:
    left, top, right, bottom = box
    return (
        min(
            left - _PRICE_BAND_GLOW_PAD_X - _PRICE_RIBBON_FOLD_WIDTH,
            left + _PRICE_BAND_SHADOW_OFFSET_X,
        ),
        min(top - _PRICE_BAND_GLOW_PAD_Y, top + _PRICE_BAND_SHADOW_OFFSET_Y),
        max(
            right + _PRICE_BAND_GLOW_PAD_X + _PRICE_RIBBON_FOLD_WIDTH,
            right + _PRICE_BAND_SHADOW_OFFSET_X,
        ),
        max(bottom + _PRICE_BAND_GLOW_PAD_Y, bottom + _PRICE_BAND_SHADOW_OFFSET_Y),
    )


def _brand_signature_outer_box(box: Box) -> Box:
    left, top, right, bottom = box
    return (
        left - _BRAND_SIGNATURE_GLOW_PAD,
        top - _BRAND_SIGNATURE_GLOW_PAD,
        right + _BRAND_SIGNATURE_GLOW_PAD,
        bottom + _BRAND_SIGNATURE_GLOW_PAD,
    )


def _clamped_box(box: Box) -> Box:
    left, top, right, bottom = box
    return (
        max(0, left),
        max(0, top),
        min(_CANVAS_WIDTH, right),
        min(_CANVAS_HEIGHT, bottom),
    )


def _clamped_to_box(box: Box, container: Box) -> Box:
    left, top, right, bottom = box
    return (
        max(container[0], left),
        max(container[1], top),
        min(container[2], right),
        min(container[3], bottom),
    )


def _box_contains(container: Box, candidate: Box) -> bool:
    return (
        candidate[0] >= container[0]
        and candidate[1] >= container[1]
        and candidate[2] <= container[2]
        and candidate[3] <= container[3]
    )


def _draw_title_tagline(
    *,
    overlay: Image.Image,
    product_title: str,
    product_tagline: str | None,
    safe_box: Box,
    special_offer_id: str | None,
) -> None:
    draw = ImageDraw.Draw(overlay, "RGBA")
    plan = _plan_title_tagline_text(
        draw=draw,
        product_title=product_title,
        product_tagline=product_tagline,
        safe_box=safe_box,
        special_offer_id=special_offer_id,
    )
    for run in plan.runs:
        draw.text(
            run.position,
            run.text,
            font=run.font,
            fill=run.fill,
            stroke_width=run.stroke_width,
            stroke_fill=run.stroke_fill,
        )


def _plan_title_tagline_text(
    *,
    draw: ImageDraw.ImageDraw,
    product_title: str,
    product_tagline: str | None,
    safe_box: Box,
    special_offer_id: str | None,
) -> _TitleTaglineTextPlan:
    left, top, right, bottom = safe_box
    content_left = left + _TITLE_PADDING_X
    content_top = top + _TITLE_PADDING_Y
    content_right = right - _TITLE_PADDING_X
    content_bottom = bottom - _TITLE_PADDING_Y
    max_width = content_right - content_left
    cursor_y = content_top
    runs: list[_PlannedTextRun] = []

    if product_tagline:
        tagline_font = _fit_font_to_width(
            draw=draw,
            text=product_tagline,
            max_width=max_width,
            initial_size=_TAGLINE_FONT_SIZE,
            min_size=_TAGLINE_MIN_FONT_SIZE,
            stroke_width=_TAGLINE_STROKE_WIDTH,
            special_offer_id=special_offer_id,
        )
        tagline = _truncate_to_width(
            draw=draw,
            text=product_tagline,
            font=tagline_font,
            max_width=max_width,
            stroke_width=_TAGLINE_STROKE_WIDTH,
        )
        runs.append(
            _PlannedTextRun(
                text=tagline,
                font=tagline_font,
                position=(content_left, cursor_y),
                fill=_TAGLINE_FILL,
                stroke_width=_TAGLINE_STROKE_WIDTH,
                stroke_fill=_TEXT_STROKE_FILL,
            )
        )
        tagline_bbox = draw.textbbox(
            (0, 0),
            tagline,
            font=tagline_font,
            stroke_width=_TAGLINE_STROKE_WIDTH,
        )
        cursor_y += (tagline_bbox[3] - tagline_bbox[1]) + _TAGLINE_GAP

    title_max_height = max(content_bottom - cursor_y, 1)
    title_font, title_lines, line_height = _fit_title_lines(
        draw=draw,
        text=product_title,
        max_width=max_width,
        max_height=title_max_height,
        special_offer_id=special_offer_id,
    )
    for line in title_lines:
        if cursor_y + line_height > content_bottom:
            break
        runs.append(
            _PlannedTextRun(
                text=line,
                font=title_font,
                position=(content_left, cursor_y),
                fill=_TEXT_FILL,
                stroke_width=_TEXT_STROKE_WIDTH,
                stroke_fill=_TEXT_STROKE_FILL,
            )
        )
        cursor_y += line_height + _TITLE_LINE_GAP

    return _TitleTaglineTextPlan(
        runs=tuple(runs),
        bounds=_planned_text_bounds(draw=draw, runs=runs),
    )


def _planned_text_bounds(
    *,
    draw: ImageDraw.ImageDraw,
    runs: Sequence[_PlannedTextRun],
) -> Box | None:
    bounds: Box | None = None
    for run in runs:
        run_bounds = draw.textbbox(
            run.position,
            run.text,
            font=run.font,
            stroke_width=run.stroke_width,
        )
        if bounds is None:
            bounds = run_bounds
            continue
        bounds = (
            min(bounds[0], run_bounds[0]),
            min(bounds[1], run_bounds[1]),
            max(bounds[2], run_bounds[2]),
            max(bounds[3], run_bounds[3]),
        )
    return bounds


def _draw_art_readability_scrims(*, overlay: Image.Image, art_box: Box) -> None:
    left, top, right, bottom = art_box
    width = right - left
    height = bottom - top
    top_height = min(360, height)
    bottom_height = min(400, height)

    top_scrim = Image.new("RGBA", (width, top_height), (0, 0, 0, 0))
    bottom_scrim = Image.new("RGBA", (width, bottom_height), (0, 0, 0, 0))
    try:
        _draw_vertical_alpha_gradient(
            top_scrim,
            box=(0, 0, width, top_height),
            start_color=_ART_TOP_SCRIM,
            end_color=(*_ART_TOP_SCRIM[:3], 0),
        )
        _draw_vertical_alpha_gradient(
            bottom_scrim,
            box=(0, 0, width, bottom_height),
            start_color=(*_ART_BOTTOM_SCRIM[:3], 0),
            end_color=_ART_BOTTOM_SCRIM,
        )
        overlay.alpha_composite(top_scrim, dest=(left, top))
        overlay.alpha_composite(bottom_scrim, dest=(left, bottom - bottom_height))
    finally:
        top_scrim.close()
        bottom_scrim.close()


def _draw_vertical_alpha_gradient(
    image: Image.Image,
    *,
    box: Box,
    start_color: tuple[int, int, int, int],
    end_color: tuple[int, int, int, int],
) -> None:
    left, top, right, bottom = box
    draw = ImageDraw.Draw(image, "RGBA")
    height = max(bottom - top, 1)
    for y in range(height):
        ratio = y / max(height - 1, 1)
        color = _interpolate_color(start_color, end_color, ratio)
        draw.line((left, top + y, right, top + y), fill=color)


def _price_gradient_color(ratio: float) -> tuple[int, int, int, int]:
    if ratio <= 0.48:
        local_ratio = ratio / 0.48
        return _interpolate_color(
            _PRICE_GRADIENT_START,
            _PRICE_GRADIENT_MID,
            local_ratio,
        )
    local_ratio = (ratio - 0.48) / 0.52
    return _interpolate_color(
        _PRICE_GRADIENT_MID,
        _PRICE_GRADIENT_END,
        local_ratio,
    )


def _background_gradient_color(ratio: float) -> tuple[int, int, int]:
    if ratio <= 0.52:
        local_ratio = ratio / 0.52
        return _interpolate_rgb(_BACKGROUND_TOP, _BACKGROUND_MID, local_ratio)
    local_ratio = (ratio - 0.52) / 0.48
    return _interpolate_rgb(_BACKGROUND_MID, _BACKGROUND_BOTTOM, local_ratio)


def _interpolate_rgb(
    start_color: tuple[int, int, int],
    end_color: tuple[int, int, int],
    ratio: float,
) -> tuple[int, int, int]:
    return tuple(
        int(round(start + ((end - start) * ratio)))
        for start, end in zip(start_color, end_color, strict=True)
    )


def _interpolate_color(
    start_color: tuple[int, int, int, int],
    end_color: tuple[int, int, int, int],
    ratio: float,
) -> tuple[int, int, int, int]:
    return tuple(
        int(round(start + ((end - start) * ratio)))
        for start, end in zip(start_color, end_color, strict=True)
    )


def _load_logo(*, special_offer_id: str | None = None) -> Image.Image:
    stage = "logo_load_started"
    if not _LOGO_PATH.is_file():
        _raise_asset_unavailable(
            asset_name="logo",
            path=_LOGO_PATH,
            stage=stage,
            special_offer_id=special_offer_id,
        )
    try:
        with Image.open(_LOGO_PATH) as raw_logo:
            if str(raw_logo.format or "").upper() != "PNG":
                _raise_asset_unavailable(
                    asset_name="logo",
                    path=_LOGO_PATH,
                    stage=stage,
                    special_offer_id=special_offer_id,
                )
            if "A" not in raw_logo.getbands():
                _raise_asset_unavailable(
                    asset_name="logo",
                    path=_LOGO_PATH,
                    stage=stage,
                    special_offer_id=special_offer_id,
                )
            return raw_logo.convert("RGBA")
    except OSError as exc:
        _raise_asset_unavailable(
            asset_name="logo",
            path=_LOGO_PATH,
            stage=stage,
            special_offer_id=special_offer_id,
            cause=exc,
        )


def _draw_price(
    *,
    draw: ImageDraw.ImageDraw,
    price_amount_cents: int,
    price_currency: str = "sek",
    box: Box,
    special_offer_id: str | None,
) -> None:
    stage = "font_load_started"
    _log_composition_stage(
        stage,
        special_offer_id=special_offer_id,
        **_asset_log_context(),
    )
    try:
        _load_price_font(special_offer_id=special_offer_id)
    except Exception as exc:
        _annotate_exception_stage(exc, stage)
        _log_composition_exception(
            special_offer_id=special_offer_id,
            stage=stage,
            error_code=_error_code(exc),
            status_code=_status_code(exc),
            exc=exc,
        )
        raise
    _log_composition_stage(
        "font_load_completed",
        special_offer_id=special_offer_id,
        font_path=str(_FONT_PATH),
    )
    plan = _plan_price_text(
        draw=draw,
        price_amount_cents=price_amount_cents,
        price_currency=price_currency,
        box=box,
        special_offer_id=special_offer_id,
    )
    draw.text(
        plan.position,
        plan.text,
        font=plan.font,
        fill=_PRICE_FILL,
        stroke_width=_PRICE_STROKE_WIDTH,
        stroke_fill=_PRICE_STROKE_FILL,
    )


def _plan_price_text(
    *,
    draw: ImageDraw.ImageDraw,
    price_amount_cents: int,
    price_currency: str = "sek",
    box: Box,
    special_offer_id: str | None,
) -> _PriceTextPlan:
    price_text = _format_price(price_amount_cents, price_currency)
    font = _fit_font_to_box(
        text=price_text,
        max_width=(box[2] - box[0]) - _PRICE_TEXT_HORIZONTAL_PADDING,
        max_height=(box[3] - box[1]) - _PRICE_TEXT_VERTICAL_PADDING,
        initial_size=_PRICE_FONT_SIZE,
        min_size=_PRICE_MIN_FONT_SIZE,
        special_offer_id=special_offer_id,
    )
    text_bbox = draw.textbbox(
        (0, 0),
        price_text,
        font=font,
        stroke_width=_PRICE_STROKE_WIDTH,
    )
    text_width = text_bbox[2] - text_bbox[0]
    text_height = text_bbox[3] - text_bbox[1]
    text_x = box[0] + (((box[2] - box[0]) - text_width) // 2) - text_bbox[0]
    text_y = box[1] + (((box[3] - box[1]) - text_height) // 2) - text_bbox[1]
    bounds = draw.textbbox(
        (text_x, text_y),
        price_text,
        font=font,
        stroke_width=_PRICE_STROKE_WIDTH,
    )
    return _PriceTextPlan(
        text=price_text,
        font=font,
        position=(text_x, text_y),
        bounds=bounds,
    )


def _load_price_font(*, special_offer_id: str | None = None) -> ImageFont.FreeTypeFont:
    return _load_font(_PRICE_FONT_SIZE, special_offer_id=special_offer_id)


def _load_font(
    size: int,
    *,
    special_offer_id: str | None = None,
) -> ImageFont.FreeTypeFont:
    stage = "font_load_started"
    if not _FONT_PATH.is_file():
        return ImageFont.load_default(size=size)
    try:
        return ImageFont.truetype(str(_FONT_PATH), size)
    except OSError as exc:
        _raise_asset_unavailable(
            asset_name="price_font",
            path=_FONT_PATH,
            stage=stage,
            special_offer_id=special_offer_id,
            cause=exc,
        )


def _fit_font_to_box(
    *,
    text: str,
    max_width: int,
    max_height: int,
    initial_size: int,
    min_size: int,
    special_offer_id: str | None,
) -> ImageFont.FreeTypeFont:
    for size in range(initial_size, min_size - 1, -4):
        font = _load_font(size, special_offer_id=special_offer_id)
        probe = Image.new("RGB", (1, 1))
        try:
            draw = ImageDraw.Draw(probe)
            bbox = draw.textbbox(
                (0, 0),
                text,
                font=font,
                stroke_width=_PRICE_STROKE_WIDTH,
            )
        finally:
            probe.close()
        if bbox[2] - bbox[0] <= max_width and bbox[3] - bbox[1] <= max_height:
            return font
    return _load_font(min_size, special_offer_id=special_offer_id)


def _fit_font_to_width(
    *,
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    initial_size: int,
    min_size: int,
    stroke_width: int,
    special_offer_id: str | None,
) -> ImageFont.FreeTypeFont:
    for size in range(initial_size, min_size - 1, -2):
        font = _load_font(size, special_offer_id=special_offer_id)
        if (
            _text_width(
                draw=draw,
                text=text,
                font=font,
                stroke_width=stroke_width,
            )
            <= max_width
        ):
            return font
    return _load_font(min_size, special_offer_id=special_offer_id)


def _fit_title_lines(
    *,
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_height: int,
    special_offer_id: str | None,
) -> tuple[ImageFont.FreeTypeFont, tuple[str, ...], int]:
    fallback_font = _load_font(_TITLE_MIN_FONT_SIZE, special_offer_id=special_offer_id)
    fallback_lines = tuple(
        _wrap_text(
            draw=draw,
            text=text,
            font=fallback_font,
            max_width=max_width,
            max_lines=3,
            stroke_width=_TEXT_STROKE_WIDTH,
        )
    )
    fallback_line_height = _line_height(
        draw=draw,
        font=fallback_font,
        stroke_width=_TEXT_STROKE_WIDTH,
    )

    for size in range(_TITLE_FONT_SIZE, _TITLE_MIN_FONT_SIZE - 1, -4):
        font = _load_font(size, special_offer_id=special_offer_id)
        lines = tuple(
            _wrap_text(
                draw=draw,
                text=text,
                font=font,
                max_width=max_width,
                max_lines=3,
                stroke_width=_TEXT_STROKE_WIDTH,
            )
        )
        if not lines:
            continue
        line_height = _line_height(
            draw=draw,
            font=font,
            stroke_width=_TEXT_STROKE_WIDTH,
        )
        total_height = (line_height * len(lines)) + (
            _TITLE_LINE_GAP * max(len(lines) - 1, 0)
        )
        if total_height <= max_height:
            return font, lines, line_height

    return fallback_font, fallback_lines, fallback_line_height


def _wrap_text(
    *,
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int,
    stroke_width: int = _TEXT_STROKE_WIDTH,
) -> list[str]:
    words = str(text).split()
    if not words:
        return []

    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if (
            _text_width(
                draw=draw,
                text=candidate,
                font=font,
                stroke_width=stroke_width,
            )
            <= max_width
        ):
            current = candidate
            continue
        if current:
            lines.append(current)
            current = word
        else:
            lines.append(
                _truncate_to_width(
                    draw=draw,
                    text=word,
                    font=font,
                    max_width=max_width,
                    stroke_width=stroke_width,
                )
            )
            current = ""
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines and current and current not in lines:
        lines[-1] = _truncate_to_width(
            draw=draw,
            text=lines[-1],
            font=font,
            max_width=max_width,
            stroke_width=stroke_width,
        )
    return [
        _truncate_to_width(
            draw=draw,
            text=line,
            font=font,
            max_width=max_width,
            stroke_width=stroke_width,
        )
        for line in lines[:max_lines]
    ]


def _truncate_to_width(
    *,
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    stroke_width: int = _TEXT_STROKE_WIDTH,
) -> str:
    normalized = str(text).strip()
    if (
        _text_width(
            draw=draw,
            text=normalized,
            font=font,
            stroke_width=stroke_width,
        )
        <= max_width
    ):
        return normalized
    suffix = "..."
    candidate = normalized
    while candidate:
        candidate = candidate[:-1].rstrip()
        truncated = f"{candidate}{suffix}" if candidate else suffix
        if (
            _text_width(
                draw=draw,
                text=truncated,
                font=font,
                stroke_width=stroke_width,
            )
            <= max_width
        ):
            return truncated
    return suffix


def _line_height(
    *,
    draw: ImageDraw.ImageDraw,
    font: ImageFont.FreeTypeFont,
    stroke_width: int = _TEXT_STROKE_WIDTH,
) -> int:
    bbox = draw.textbbox((0, 0), "Ag", font=font, stroke_width=stroke_width)
    return bbox[3] - bbox[1]


def _text_width(
    *,
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    stroke_width: int = _TEXT_STROKE_WIDTH,
) -> int:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    return bbox[2] - bbox[0]


def _format_price(price_amount_cents: int, price_currency: str = "sek") -> str:
    return format_special_offer_price(
        amount_cents=price_amount_cents,
        price_currency=price_currency,
    )


def _asset_state(path: Path) -> dict[str, Any]:
    exists = path.is_file()
    readable = False
    if exists:
        try:
            with path.open("rb") as handle:
                handle.read(1)
            readable = True
        except OSError:
            readable = False
    return {
        "path": str(path),
        "exists": exists,
        "readable": readable,
    }


def _asset_domain_error(
    *,
    asset_name: str,
    path: Path,
    stage: str,
) -> SpecialOfferDomainError:
    return SpecialOfferDomainError(
        _ASSET_UNAVAILABLE_ERROR_CODE,
        status_code=503,
        context={
            "asset": asset_name,
            "path": str(path),
            "stage": stage,
        },
    )


def _raise_asset_unavailable(
    *,
    asset_name: str,
    path: Path,
    stage: str,
    special_offer_id: str | None,
    cause: OSError | None = None,
) -> NoReturn:
    exc = _asset_domain_error(asset_name=asset_name, path=path, stage=stage)
    _annotate_exception_stage(exc, stage)
    _log_asset_validation_failure(
        asset_name=asset_name,
        path=path,
        stage=stage,
        special_offer_id=special_offer_id,
        exc=exc,
    )
    if cause is not None:
        raise exc from cause
    raise exc


def _log_asset_validation_failure(
    *,
    asset_name: str,
    path: Path,
    stage: str,
    special_offer_id: str | None,
    exc: BaseException,
) -> None:
    logger.error(
        "Special Offer composition asset unavailable",
        extra={
            "event": "special_offer_composition_asset_unavailable",
            "special_offer_id": special_offer_id,
            "stage": stage,
            "asset": asset_name,
            **_asset_state(path),
            "error_code": _error_code(exc),
            "status_code": _status_code(exc),
            "exception_type": exc.__class__.__name__,
        },
    )


def _asset_log_context() -> dict[str, Any]:
    logo_state = _asset_state(_LOGO_PATH)
    font_state = _asset_state(_FONT_PATH)
    return {
        "logo_path": logo_state["path"],
        "logo_exists": logo_state["exists"],
        "logo_readable": logo_state["readable"],
        "font_path": font_state["path"],
        "font_path_exists": font_state["exists"],
        "font_path_readable": font_state["readable"],
        "cwd": str(Path.cwd()),
        "repo_root": str(_REPO_ROOT),
    }


def _log_composition_stage(
    stage: str,
    *,
    special_offer_id: str | None,
    **context: Any,
) -> None:
    special_offer_observability.log_stage(
        logger,
        "special_offer_composition_stage",
        stage,
        special_offer_id=special_offer_id,
        **context,
    )


def _log_composition_exception(
    *,
    special_offer_id: str | None,
    stage: str,
    error_code: str,
    status_code: int,
    exc: BaseException,
) -> None:
    special_offer_observability.log_exception(
        logger,
        "special_offer_composition_failed",
        special_offer_id=special_offer_id,
        stage=stage,
        error_code=error_code,
        status_code=status_code,
        exc=exc,
    )


def _failure_stage(exc: BaseException, *, default: str) -> str:
    return special_offer_observability.failure_stage(exc, default=default)


def _annotate_exception_stage(exc: BaseException, stage: str) -> None:
    special_offer_observability.annotate_exception_stage(exc, stage)


def _error_code(exc: BaseException) -> str:
    return special_offer_observability.error_code(exc)


def _status_code(exc: BaseException) -> int:
    return special_offer_observability.status_code(exc)


__all__ = [
    "SpecialOfferCompositionLayout",
    "SpecialOfferCompositionSource",
    "compose_special_offer_image",
    "special_offer_composition_asset_manifest",
    "validate_special_offer_composition_assets",
]
