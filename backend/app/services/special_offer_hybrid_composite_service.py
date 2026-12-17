from __future__ import annotations

from contextlib import asynccontextmanager
from io import BytesIO
import logging
from typing import Any, AsyncIterator, Mapping, Sequence
from uuid import UUID, uuid4

import httpx
from psycopg import Error as PsycopgError
from psycopg.rows import dict_row

from ..config import settings
from ..repositories import special_offer_key_art_repository as key_art_repo
from . import special_offer_composition_service as composition
from .special_offer_composite_image_storage_service import (
    persist_special_offer_composite_bytes,
)
from .special_offer_composite_rendered_facts_service import (
    RENDERED_FACTS_HASH_VERSION,
    compute_current_composite_rendered_facts_hash,
)
from .special_offer_composite_service import (
    _build_composition_sources,
    _create_attempt,
    _delete_active_output,
    _get_active_output_for_update,
    _insert_active_output,
    _insert_pending_media_asset,
    _insert_source_rows,
    _lock_special_offer,
    _map_database_error,
    _mark_attempt_failed,
    _normalize_optional_text,
    _normalize_uuid,
    _require_product_title,
    _set_attempt_status,
    _validate_source_alignment,
    _validate_price_amount,
    _write_transaction,
)
from .special_offer_media_ready_service import finalize_special_offer_media_ready
from .special_offer_output_versioning import (
    LANDSCAPE_LUXURY_HYBRID_V1,
    spec_metadata,
)
from .special_offer_readiness_projection_service import format_special_offer_price,education_offer_facts
from .special_offer_source_resolution_service import ResolvedSource
from .special_offer_source_resolution_service import resolve_special_offer_sources
from .special_offers_service import SpecialOfferDomainError, get_offer
from .storage_service import (
    StorageObjectNotFoundError,
    StorageServiceError,
    get_storage_service,
    storage_http_limits,
    storage_http_timeout,
)

logger = logging.getLogger(__name__)

_HYBRID_TITLE_SAFE_BOX: composition.Box = (118, 286, 760, 668)
_HYBRID_BRAND_SIGNATURE_BOX: composition.Box = (96, 82, 608, 238)
_HYBRID_PRICE_BAND_BOX: composition.Box = (96, 722, 946, 892)
_HYBRID_PRICE_SAFE_ZONE: composition.Box = (42, 664, 1012, 920)
_HYBRID_COPY_VEIL_BOX: composition.Box = (64, 70, 788, 926)
_HYBRID_PRICE_PANEL_FILL = (255, 220, 136, 238)
_HYBRID_PRICE_PANEL_EDGE_FILL = (255, 251, 229, 188)
_HYBRID_PRICE_PANEL_SHADOW_FILL = (86, 44, 4, 46)
_HYBRID_PRICE_PANEL_LABEL_FILL = (96, 54, 8, 218)
_HYBRID_TITLE_FONT_SIZE = 116
_HYBRID_TITLE_MIN_FONT_SIZE = 60
_HYBRID_TITLE_FLOOR_FONT_SIZE = 40
# Allow the title to extend downward without overlapping the price.
_HYBRID_TITLE_EXTENDED_BOTTOM = _HYBRID_PRICE_BAND_BOX[1] - 16
_HYBRID_TITLE_LINE_GAP = 8


async def create_special_offer_hybrid_composite(
    db: Any,
    *,
    special_offer_id: UUID | str,
    overwrite: bool = True,
) -> dict[str, Any]:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    offer = await get_offer(db, normalized_special_offer_id)
    price_amount = _validate_price_amount(int(offer.price_amount_cents))
    product_title = _require_product_title(getattr(offer, "product_title", None))
    product_tagline = _normalize_optional_text(getattr(offer, "product_tagline", None))
    state_hash_snapshot = str(offer.state_hash)

    resolved_sources = await resolve_special_offer_sources(
        db,
        normalized_special_offer_id,
    )
    source_art_binding = await _get_current_key_art_binding(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    if source_art_binding is None:
        raise SpecialOfferDomainError("key_art_source_not_ready", status_code=409)

    source_art_generation_id = _normalize_uuid(
        source_art_binding.get("generation_id"),
        code="key_art_source_not_ready",
    )
    source_art_path = str(
        source_art_binding.get("source_media_playback_object_path") or ""
    ).strip()
    if not source_art_path:
        raise SpecialOfferDomainError("key_art_source_not_ready", status_code=409)

    async with _connection_scope(db) as conn:
        education_inputs=None
        if getattr(offer,'terms_version',None) is not None:
            education_inputs=await _read_education_rendering_inputs(conn,offer)
            if [(str(s.course_id),s.position,str(s.media_asset_id)) for s in resolved_sources] != [
                (r['course_id'],r['position'],r['media_asset_id']) for r in education_inputs['course_prices']]:
                raise SpecialOfferDomainError('special_offer_output_conflict',status_code=409)
            rendered_facts_hash_snapshot=education_inputs['rendered_facts_hash']
        else:
            rendered_facts_hash_snapshot = (
                await compute_current_composite_rendered_facts_hash(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    output_spec=LANDSCAPE_LUXURY_HYBRID_V1,
                )
            )

    attempt_id = await _create_attempt(
        db,
        special_offer_id=normalized_special_offer_id,
        state_hash=state_hash_snapshot,
    )

    stage = "hybrid_source_download_started"
    try:
        source_art_bytes = await _download_key_art_source_bytes(source_art_path)
        course_source_bytes = await _load_course_source_bytes(
            db,
            resolved_sources=resolved_sources,
        )
        expected_course_count = len(getattr(offer, "courses", []) or resolved_sources)
        _validate_source_alignment(
            source_bytes=course_source_bytes,
            resolved_sources=resolved_sources,
            expected_course_count=expected_course_count,
        )
        composition_sources = _build_composition_sources(
            source_bytes=course_source_bytes,
            resolved_sources=resolved_sources,
        )
        stage = "hybrid_image_composition_started"
        composed_bytes = compose_special_offer_hybrid_image_bytes(
            source_art_bytes=source_art_bytes,
            sources=composition_sources,
            price_amount_cents=price_amount,
            price_currency=str(offer.price_currency),
            product_title=product_title,
            product_tagline=product_tagline,
            special_offer_id=normalized_special_offer_id,
            **({'education_terms':education_inputs} if education_inputs else {}),
        )

        media_asset_id = uuid4()
        stage = "hybrid_image_upload_started"
        storage_write = await persist_special_offer_composite_bytes(
            special_offer_id=normalized_special_offer_id,
            state_hash=state_hash_snapshot,
            media_asset_id=media_asset_id,
            image_bytes=composed_bytes,
        )

        async with _write_transaction(db) as conn:
            await _set_attempt_status(
                conn,
                attempt_id=attempt_id,
                status="processing",
            )
            locked_offer = await _lock_special_offer(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
            current_state_hash = str(locked_offer["state_hash"])

            current_rendered_facts_hash = (
                await compute_current_composite_rendered_facts_hash(
                    conn,
                    special_offer_id=normalized_special_offer_id,
                    output_spec=LANDSCAPE_LUXURY_HYBRID_V1,
                )
            )
            if current_rendered_facts_hash != rendered_facts_hash_snapshot:
                raise SpecialOfferDomainError(
                    "special_offer_output_conflict",
                    status_code=409,
                )

            current_binding = await key_art_repo.get_current_key_art_binding(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
            if (
                current_binding is None
                or _normalize_uuid(
                    current_binding.get("generation_id"),
                    code="key_art_source_not_ready",
                )
                != source_art_generation_id
            ):
                raise SpecialOfferDomainError(
                    "key_art_source_not_ready",
                    status_code=409,
                )

            existing_output = await _get_active_output_for_update(
                conn,
                special_offer_id=normalized_special_offer_id,
            )
            if existing_output is not None and not bool(overwrite):
                raise SpecialOfferDomainError(
                    "special_offer_asset_already_exists",
                    status_code=409,
                )

            await _insert_pending_media_asset(conn, storage_write=storage_write)
            ready_asset = await finalize_special_offer_media_ready(
                conn,
                media_asset_id=storage_write.media_asset_id,
                original_object_path=storage_write.original_object_path,
                playback_object_path=storage_write.playback_object_path,
            )

            if existing_output is not None:
                await _delete_active_output(
                    conn,
                    output_id=str(existing_output["id"]),
                )

            output_row = await _insert_active_output(
                conn,
                special_offer_id=normalized_special_offer_id,
                media_asset_id=str(storage_write.media_asset_id),
                state_hash=current_state_hash,
                output_spec=LANDSCAPE_LUXURY_HYBRID_V1,
                source_art_generation_id=source_art_generation_id,
                rendered_facts_hash=current_rendered_facts_hash,
                rendered_facts_hash_version=RENDERED_FACTS_HASH_VERSION,
            )
            await _insert_source_rows(
                conn,
                output_id=str(output_row["id"]),
                resolved_sources=resolved_sources,
            )
            await _set_attempt_status(
                conn,
                attempt_id=attempt_id,
                status="succeeded",
            )

        return {
            "special_offer_id": UUID(normalized_special_offer_id),
            "output_id": output_row["id"],
            "media_asset_id": ready_asset["id"],
            "state_hash": current_state_hash,
            "source_art_generation_id": source_art_generation_id,
            "rendered_facts_hash": current_rendered_facts_hash,
            "rendered_facts_hash_version": RENDERED_FACTS_HASH_VERSION,
            **spec_metadata(LANDSCAPE_LUXURY_HYBRID_V1),
            "attempt_id": UUID(attempt_id),
            "status": "succeeded",
            "source_count": len(resolved_sources),
            "overwrite_applied": existing_output is not None,
        }
    except SpecialOfferDomainError:
        await _mark_attempt_failed(db, attempt_id=attempt_id)
        raise
    except PsycopgError as exc:
        mapped_exc = _map_database_error(exc)
        await _mark_attempt_failed(db, attempt_id=attempt_id)
        raise mapped_exc from exc
    except Exception as exc:
        logger.exception(
            "special_offer_hybrid_composite_failed",
            extra={
                "special_offer_id": normalized_special_offer_id,
                "stage": stage,
            },
        )
        await _mark_attempt_failed(db, attempt_id=attempt_id)
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
            context={"stage": stage},
        ) from exc


def compose_special_offer_hybrid_image_bytes(
    *,
    source_art_bytes: bytes,
    sources: Sequence[composition.SpecialOfferCompositionSource | Mapping[str, Any]],
    price_amount_cents: int,
    price_currency: str,
    product_title: str,
    product_tagline: str | None,
    special_offer_id: str | None = None,
    education_terms: Mapping[str,Any] | None = None,
) -> bytes:
    try:
        from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
    except ImportError as exc:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        ) from exc

    normalized_sources = composition._require_composition_sources(sources)
    normalized_price_amount = composition._require_price_amount(price_amount_cents)
    normalized_title = composition._require_product_title(product_title)
    normalized_tagline = composition._normalize_optional_text(product_tagline)
    education_lines=education_commercial_lines(education_terms)
    layout = _hybrid_layout(len(normalized_sources))

    try:
        source = Image.open(BytesIO(source_art_bytes)).convert("RGB")
    except Exception as exc:
        raise SpecialOfferDomainError(
            "key_art_source_not_ready", status_code=409
        ) from exc

    _require_source_art_content(source)

    try:
        sharpened_source = source.filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=105, threshold=2)
        )
        source.close()
        source = sharpened_source
        source = ImageEnhance.Sharpness(source).enhance(1.10)
        source = ImageEnhance.Color(source).enhance(1.08)
        source = ImageEnhance.Contrast(source).enhance(1.08)
        base_image = _cover_crop(
            source,
            composition._CANVAS_WIDTH,
            composition._CANVAS_HEIGHT,
        )
        try:
            _draw_hybrid_source_art_atmosphere(
                base_image=base_image,
                image_module=Image,
                draw_module=ImageDraw,
                filter_module=ImageFilter,
            )
            composed_image = _apply_hybrid_editorial_overlays(
                base_image=base_image,
                layout=layout,
                price_amount_cents=normalized_price_amount,
                price_currency=price_currency,
                product_title=normalized_title,
                product_tagline=normalized_tagline,
                special_offer_id=special_offer_id,
                education_lines=education_lines,
            )
            try:
                output = BytesIO()
                composed_image.save(
                    output,
                    format="JPEG",
                    quality=94,
                    subsampling=0,
                    progressive=False,
                    optimize=False,
                )
                return output.getvalue()
            finally:
                composed_image.close()
        finally:
            base_image.close()
    finally:
        source.close()


_SOURCE_ART_MIN_CHANNEL_STDDEV = 20.0


def _require_source_art_content(image: Any) -> None:
    from PIL import ImageStat

    stddev = ImageStat.Stat(image).stddev
    if max(stddev) < _SOURCE_ART_MIN_CHANNEL_STDDEV:
        raise SpecialOfferDomainError(
            "key_art_source_without_content",
            status_code=409,
            context={
                "channel_stddev": [round(value, 2) for value in stddev],
                "required_min_stddev": _SOURCE_ART_MIN_CHANNEL_STDDEV,
            },
        )


def _hybrid_layout(source_count: int) -> composition.SpecialOfferCompositionLayout:
    if not 1 <= source_count <= 5:
        raise SpecialOfferDomainError(
            "special_offer_invalid_course_count", status_code=400
        )
    return composition.SpecialOfferCompositionLayout(
        hero_box=composition._ART_BOX,
        support_boxes=(),
        price_band_box=_HYBRID_PRICE_BAND_BOX,
        price_safe_box=_HYBRID_PRICE_SAFE_ZONE,
        brand_signature_box=_HYBRID_BRAND_SIGNATURE_BOX,
        title_safe_box=_HYBRID_TITLE_SAFE_BOX,
    )


def _draw_hybrid_source_art_atmosphere(
    *,
    base_image: Any,
    image_module: Any,
    draw_module: Any,
    filter_module: Any,
) -> None:
    atmosphere = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    try:
        draw = draw_module.Draw(atmosphere, "RGBA")
        draw.rectangle(
            (0, 0, 760, composition._CANVAS_HEIGHT),
            fill=(255, 244, 218, 4),
        )
        draw.rectangle(
            (0, 730, 1040, composition._CANVAS_HEIGHT),
            fill=(255, 220, 146, 5),
        )
        blurred = atmosphere.filter(filter_module.GaussianBlur(12))
        try:
            base_rgba = base_image.convert("RGBA")
            try:
                merged = image_module.alpha_composite(base_rgba, blurred)
                try:
                    merged_rgb = merged.convert("RGB")
                    try:
                        base_image.paste(merged_rgb)
                    finally:
                        merged_rgb.close()
                finally:
                    merged.close()
            finally:
                base_rgba.close()
        finally:
            blurred.close()
    finally:
        atmosphere.close()


def _apply_hybrid_editorial_overlays(
    *,
    base_image: Any,
    layout: composition.SpecialOfferCompositionLayout,
    price_amount_cents: int,
    price_currency: str,
    product_title: str,
    product_tagline: str | None,
    special_offer_id: str | None,
    education_lines: tuple[str,...] = (),
) -> Any:
    base_rgba = base_image.convert("RGBA")
    overlay = composition.Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
    try:
        _draw_hybrid_depth_overlays(overlay=overlay, layout=layout)
        _draw_hybrid_copy_veil(overlay=overlay, box=_HYBRID_COPY_VEIL_BOX)
        _draw_hybrid_brand_signature(
            overlay=overlay,
            box=layout.brand_signature_box,
            special_offer_id=special_offer_id,
        )
        _draw_hybrid_title_tagline(
            overlay=overlay,
            product_title=product_title,
            product_tagline=product_tagline,
            safe_box=layout.title_safe_box,
            special_offer_id=special_offer_id,
        )
        _draw_hybrid_price_band(overlay=overlay, box=layout.price_band_box)
        _draw_hybrid_price_panel(
            overlay=overlay,
            price_amount_cents=price_amount_cents,
            price_currency=price_currency,
            box=layout.price_band_box,
            label='PAKETPRIS' if education_lines else 'SPECIALPRIS',
        )
        if education_lines:
            _draw_education_commercial_facts(overlay,education_lines)
        composed = composition.Image.alpha_composite(base_rgba, overlay)
        try:
            return composed.convert("RGB")
        finally:
            composed.close()
    finally:
        overlay.close()
        base_rgba.close()


def _draw_hybrid_depth_overlays(
    *,
    overlay: Any,
    layout: composition.SpecialOfferCompositionLayout,
) -> None:
    art_left, art_top, art_right, art_bottom = composition._ART_BOX
    _draw_horizontal_alpha_gradient(
        overlay=overlay,
        box=(0, 0, art_left + 310, composition._CANVAS_HEIGHT),
        start_color=(64, 34, 8, 16),
        end_color=(64, 34, 8, 0),
    )
    _draw_horizontal_alpha_gradient(
        overlay=overlay,
        box=(art_right - 260, art_top, composition._CANVAS_WIDTH, art_bottom),
        start_color=(36, 20, 46, 0),
        end_color=(36, 20, 46, 10),
    )
    composition._draw_vertical_alpha_gradient(
        overlay,
        box=(
            0,
            composition._CANVAS_HEIGHT - 230,
            art_right,
            composition._CANVAS_HEIGHT,
        ),
        start_color=(82, 42, 6, 0),
        end_color=(82, 42, 6, 16),
    )


def _draw_hybrid_copy_veil(*, overlay: Any, box: composition.Box) -> None:
    left, top, right, bottom = box
    width = right - left
    height = bottom - top
    veil = composition.Image.new("RGBA", (width, height), (0, 0, 0, 0))
    mask = composition.Image.new("L", (width, height), 0)
    try:
        veil_draw = composition.ImageDraw.Draw(veil, "RGBA")
        for x in range(width):
            ratio = x / max(width - 1, 1)
            alpha = int(round(66 * ((1 - ratio) ** 1.72)))
            warm = _lerp_rgba(
                (255, 244, 214, alpha),
                (221, 250, 255, alpha // 4),
                ratio,
            )
            veil_draw.line((x, 0, x, height), fill=warm)
        composition._draw_vertical_alpha_gradient(
            veil,
            box=(0, max(height - 260, 0), width, height),
            start_color=(255, 220, 148, 0),
            end_color=(255, 220, 148, 14),
        )
        mask_draw = composition.ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle(
            (0, 0, width + composition._CARD_RADIUS, height),
            radius=composition._CARD_RADIUS,
            fill=255,
        )
        overlay.paste(veil, (left, top), mask)
    finally:
        veil.close()
        mask.close()


def _draw_hybrid_brand_signature(
    *,
    overlay: Any,
    box: composition.Box,
    special_offer_id: str | None,
) -> None:
    left, top, right, bottom = box
    height = bottom - top
    logo = composition._trim_logo_to_visible_bounds(
        composition._load_logo(special_offer_id=special_offer_id)
    )
    try:
        mark_size = min(height - 4, 156)
        logo.thumbnail((mark_size, mark_size), composition.Image.Resampling.LANCZOS)
        alpha = logo.getchannel("A").point(lambda value: int(value * 0.92))
        try:
            logo.putalpha(alpha)
        finally:
            alpha.close()
        logo_left = left + 4
        logo_top = top + ((height - logo.height) // 2)
        composition._paste_logo_glow(
            overlay=overlay,
            logo=logo,
            position=(logo_left, logo_top),
            fill=(138, 255, 248, 56),
            pad=38,
            blur_radius=24,
        )
        overlay.paste(logo, (logo_left, logo_top), logo)

        draw = composition.ImageDraw.Draw(overlay, "RGBA")
        text_left = logo_left + logo.width + 34
        max_width = max(right - text_left, 1)
        font = composition._fit_font_to_width(
            draw=draw,
            text="Aveli",
            max_width=max_width,
            initial_size=62,
            min_size=38,
            stroke_width=1,
            special_offer_id=special_offer_id,
        )
        bbox = draw.textbbox((0, 0), "Aveli", font=font, stroke_width=1)
        text_height = bbox[3] - bbox[1]
        draw.text(
            (text_left, top + (height // 2) - (text_height // 2) - bbox[1]),
            "Aveli",
            font=font,
            fill=(104, 82, 214, 238),
            stroke_width=1,
            stroke_fill=(255, 255, 255, 186),
        )
    finally:
        logo.close()


def _draw_hybrid_title_tagline(
    *,
    overlay: Any,
    product_title: str,
    product_tagline: str | None,
    safe_box: composition.Box,
    special_offer_id: str | None,
) -> None:
    draw = composition.ImageDraw.Draw(overlay, "RGBA")
    left, top, right, _safe_bottom = safe_box
    bottom = _HYBRID_TITLE_EXTENDED_BOTTOM
    max_width = max(right - left, 1)
    cursor_y = top
    tagline_reserved = 104 if product_tagline else 0
    title_font, title_lines, line_height = _fit_hybrid_title_lines(
        draw=draw,
        text=product_title,
        max_width=max_width,
        max_height=max((_safe_bottom - top) - tagline_reserved, 1),
        special_offer_id=special_offer_id,
        extended_max_height=max((bottom - top) - tagline_reserved, 1),
    )
    # Render every line because the title fitting step has already checked the available space.
    for line in title_lines:
        draw.text(
            (left, cursor_y),
            line,
            font=title_font,
            fill=(74, 40, 8, 255),
            stroke_width=composition._TEXT_STROKE_WIDTH,
            stroke_fill=(255, 246, 224, 236),
        )
        cursor_y += line_height + _HYBRID_TITLE_LINE_GAP

    if not product_tagline:
        return

    cursor_y += 12
    if cursor_y >= bottom:
        return
    tagline_font = composition._fit_font_to_width(
        draw=draw,
        text=product_tagline,
        max_width=max_width,
        initial_size=40,
        min_size=26,
        stroke_width=composition._TAGLINE_STROKE_WIDTH,
        special_offer_id=special_offer_id,
    )
    tagline_lines = composition._wrap_text(
        draw=draw,
        text=product_tagline.upper(),
        font=tagline_font,
        max_width=max_width,
        max_lines=2,
        stroke_width=composition._TAGLINE_STROKE_WIDTH,
    )
    tagline_line_height = composition._line_height(
        draw=draw,
        font=tagline_font,
        stroke_width=composition._TAGLINE_STROKE_WIDTH,
    )
    for line in tagline_lines:
        if cursor_y + tagline_line_height > bottom:
            break
        draw.text(
            (left + 2, cursor_y),
            line,
            font=tagline_font,
            fill=(96, 58, 16, 242),
            stroke_width=composition._TAGLINE_STROKE_WIDTH,
            stroke_fill=(255, 246, 224, 218),
        )
        cursor_y += tagline_line_height + 8


def _wrap_hybrid_title_complete(
    *,
    draw: Any,
    text: str,
    font: Any,
    max_width: int,
    break_words: bool = True,
) -> tuple[str, ...] | None:
    """Wrap the complete title greedily without clipping or adding an ellipsis."""
    stroke_width = composition._TEXT_STROKE_WIDTH

    def _fits(candidate: str) -> bool:
        return (
            composition._text_width(
                draw=draw,
                text=candidate,
                font=font,
                stroke_width=stroke_width,
            )
            <= max_width
        )

    lines: list[str] = []
    current = ""
    for word in str(text).split():
        candidate = f"{current} {word}".strip()
        if _fits(candidate):
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        remaining = word
        while remaining and not _fits(remaining):
            if not break_words:
                return None
            # Use binary search for the longest prefix that fits with a hyphen.
            low, high = 0, len(remaining) - 1
            while low < high:
                mid = (low + high + 1) // 2
                if _fits(remaining[:mid] + "-"):
                    low = mid
                else:
                    high = mid - 1
            if low <= 0:
                return None
            lines.append(remaining[:low] + "-")
            remaining = remaining[low:]
        current = remaining
    if current:
        lines.append(current)
    return tuple(lines) if lines else None


def _fit_hybrid_title_lines(
    *,
    draw: Any,
    text: str,
    max_width: int,
    max_height: int,
    special_offer_id: str | None,
    extended_max_height: int | None = None,
) -> tuple[Any, tuple[str, ...], int]:

    def _attempt(size: int, height_budget: int, *, break_words: bool):
        font = composition._load_font(size, special_offer_id=special_offer_id)
        lines = _wrap_hybrid_title_complete(
            draw=draw,
            text=text,
            font=font,
            max_width=max_width,
            break_words=break_words,
        )
        if not lines:
            return None
        line_height = composition._line_height(
            draw=draw,
            font=font,
            stroke_width=composition._TEXT_STROKE_WIDTH,
        )
        total_height = (line_height * len(lines)) + (
            _HYBRID_TITLE_LINE_GAP * max(len(lines) - 1, 0)
        )
        if total_height <= height_budget:
            return font, lines, line_height
        return None

    tall_budget = extended_max_height if extended_max_height is not None else max_height
    # Try all available sizes before splitting words.
    for break_words in (False, True):
        for size in range(_HYBRID_TITLE_FONT_SIZE, _HYBRID_TITLE_MIN_FONT_SIZE - 1, -4):
            fitted = _attempt(size, max_height, break_words=break_words)
            if fitted is not None:
                return fitted
        for size in range(
            _HYBRID_TITLE_FONT_SIZE, _HYBRID_TITLE_FLOOR_FONT_SIZE - 1, -4
        ):
            fitted = _attempt(size, tall_budget, break_words=break_words)
            if fitted is not None:
                return fitted

    raise SpecialOfferDomainError(
        "product_title_does_not_fit",
        status_code=409,
        context={
            "floor_font_size": _HYBRID_TITLE_FLOOR_FONT_SIZE,
            "max_width": max_width,
            "extended_max_height": tall_budget,
        },
    )


def _draw_hybrid_price_band(*, overlay: Any, box: composition.Box) -> None:
    left, top, right, bottom = box
    width = right - left
    height = bottom - top
    radius = 34
    draw = composition.ImageDraw.Draw(overlay, "RGBA")

    draw.rounded_rectangle(
        (left + 7, top + 9, right + 7, bottom + 9),
        radius=radius + 8,
        fill=_HYBRID_PRICE_PANEL_SHADOW_FILL,
    )
    composition._draw_blurred_rounded_box(
        overlay=overlay,
        box=(left - 18, top - 16, right + 20, bottom + 18),
        radius=radius + 20,
        fill=(255, 210, 118, 34),
        blur_radius=22,
    )

    gradient = composition.Image.new("RGBA", (width, height), _HYBRID_PRICE_PANEL_FILL)
    mask = composition.Image.new("L", (width, height), 0)
    try:
        gradient_draw = composition.ImageDraw.Draw(gradient, "RGBA")
        for x in range(width):
            ratio = x / max(width - 1, 1)
            if ratio < 0.68:
                color = _lerp_rgba(
                    (255, 224, 142, 232),
                    (255, 242, 202, 228),
                    ratio / 0.68,
                )
            else:
                color = _lerp_rgba(
                    (255, 242, 202, 228),
                    (176, 232, 235, 214),
                    (ratio - 0.68) / 0.32,
                )
            gradient_draw.line((x, 0, x, height), fill=color)
        composition._draw_vertical_alpha_gradient(
            gradient,
            box=(0, 0, width, max(height // 3, 1)),
            start_color=(255, 255, 255, 52),
            end_color=(255, 255, 255, 0),
        )
        composition._draw_vertical_alpha_gradient(
            gradient,
            box=(0, max(height // 2, 0), width, height),
            start_color=(118, 62, 8, 0),
            end_color=(118, 62, 8, 18),
        )
        mask_draw = composition.ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle((0, 0, width, height), radius=radius, fill=255)
        overlay.paste(gradient, (left, top), mask)
    finally:
        gradient.close()
        mask.close()

    draw.rounded_rectangle(
        box,
        radius=radius,
        outline=(255, 255, 246, 144),
        width=1,
    )
    draw.line(
        (left + 32, top + 21, right - 32, top + 21),
        fill=(255, 251, 229, 132),
        width=1,
    )


def _draw_hybrid_price_panel(
    *,
    overlay: Any,
    price_amount_cents: int,
    price_currency: str,
    box: composition.Box,
    label: str = 'SPECIALPRIS',
) -> None:
    draw = composition.ImageDraw.Draw(overlay, "RGBA")
    price_text = format_special_offer_price(
        amount_cents=price_amount_cents,
        price_currency=price_currency,
    )
    amount_text, currency_text = _split_price_text(price_text)
    amount_font = _fit_font_for_hybrid_price(
        draw=draw,
        text=amount_text,
        max_width=536,
        max_height=142,
        initial_size=162,
        min_size=98,
    )
    currency_font = _fit_font_for_hybrid_price(
        draw=draw,
        text=currency_text or "kr",
        max_width=150,
        max_height=82,
        initial_size=72,
        min_size=42,
    )
    label_font = _fit_font_for_hybrid_price(
        draw=draw,
        text=label,
        max_width=246,
        max_height=44,
        initial_size=38,
        min_size=26,
    )

    amount_x = box[0] + 74
    amount_bbox = draw.textbbox((0, 0), amount_text, font=amount_font, stroke_width=3)
    amount_y = (
        box[1]
        + ((box[3] - box[1]) - (amount_bbox[3] - amount_bbox[1])) // 2
        - amount_bbox[1]
    )
    draw.text(
        (amount_x, amount_y),
        amount_text,
        font=amount_font,
        fill=(92, 47, 2, 255),
        stroke_width=3,
        stroke_fill=(255, 248, 226, 206),
    )
    if currency_text:
        amount_width = amount_bbox[2] - amount_bbox[0]
        currency_bbox = draw.textbbox((0, 0), currency_text, font=currency_font)
        draw.text(
            (amount_x + amount_width + 24, amount_y + 52 - currency_bbox[1]),
            currency_text,
            font=currency_font,
            fill=(92, 47, 2, 244),
        )

    label_box = (box[2] - 326, box[1] + 68, box[2] - 56, box[3] - 66)
    draw.rounded_rectangle(
        label_box,
        radius=18,
        fill=_HYBRID_PRICE_PANEL_LABEL_FILL,
        outline=(255, 246, 216, 116),
        width=1,
    )
    _draw_centered_text(
        draw=draw,
        box=label_box,
        text=label,
        font=label_font,
        fill=(255, 248, 222, 248),
    )


def education_commercial_lines(terms):
    if terms is None:return ()
    facts=education_offer_facts(terms)
    if not facts:raise ValueError('Education rendering requires versioned terms')
    months=facts['education_duration_months']
    heading=('Ettårig utbildning' if months==12 else 'Utbildning i 9 månader')
    return (f'{heading} · Medlemskap ingår i {months} månader',)


def _draw_education_commercial_facts(overlay,lines):
    draw=composition.ImageDraw.Draw(overlay,'RGBA')
    box=(96,912,1504,990)
    draw.rounded_rectangle(box,radius=14,fill=(255,249,234,250),outline=(104,62,18,220),width=2)
    for index,line in enumerate(lines):
        font=_fit_font_for_hybrid_price(draw=draw,text=line,max_width=1360,max_height=30,initial_size=30,min_size=20)
        bbox=draw.textbbox((0,0),line,font=font)
        if bbox[2]-bbox[0]>1360:raise SpecialOfferDomainError('special_offer_output_conflict',status_code=409)
        y=box[1]+(8+index*34 if len(lines)>1 else 23)
        draw.text((box[0]+24,y-bbox[1]),line,font=font,fill=(51,34,20,255))


async def _read_education_rendering_inputs(conn,offer):
    # One statement fixes the terms, comparison inputs and their DB hash to
    # one snapshot. Final binding rechecks this hash after rendering/upload.
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('''select o.id::text,o.terms_version,o.education_duration_months,o.included_membership_months,
          o.product_title,o.product_tagline,o.price_amount_cents,o.price_currency,
          app.compute_special_offer_composite_rendered_facts_hash(o.id,%s,%s,%s) as rendered_facts_hash,
          (select jsonb_agg(jsonb_build_object('course_id',c.id::text,'position',oc.position,'media_asset_id',c.cover_media_id::text,
            'price_amount_cents',c.price_amount_cents,
            'price_currency',c.price_currency) order by oc.position)
            from app.special_offer_courses oc join app.courses c on c.id=oc.course_id where oc.special_offer_id=o.id) as course_prices
          from app.special_offers o where o.id=%s''',
          (LANDSCAPE_LUXURY_HYBRID_V1.compositor_version,LANDSCAPE_LUXURY_HYBRID_V1.output_width,
           LANDSCAPE_LUXURY_HYBRID_V1.output_height,str(offer.id)))
        row=await cur.fetchone()
    if not row or any(row[k]!=getattr(offer,k,None) for k in (
        'terms_version','education_duration_months','included_membership_months','product_title','product_tagline',
        'price_amount_cents','price_currency')):
        raise SpecialOfferDomainError('special_offer_output_conflict',status_code=409)
    education_offer_facts(row)
    return dict(row)


def _lerp_rgba(
    start: tuple[int, int, int, int],
    end: tuple[int, int, int, int],
    ratio: float,
) -> tuple[int, int, int, int]:
    bounded_ratio = max(0.0, min(1.0, ratio))
    return tuple(
        int(round(start[index] + ((end[index] - start[index]) * bounded_ratio)))
        for index in range(4)
    )


def _draw_horizontal_alpha_gradient(
    *,
    overlay: Any,
    box: composition.Box,
    start_color: tuple[int, int, int, int],
    end_color: tuple[int, int, int, int],
) -> None:
    left, top, right, bottom = box
    width = max(right - left, 1)
    draw = composition.ImageDraw.Draw(overlay, "RGBA")
    for x in range(width):
        ratio = x / max(width - 1, 1)
        draw.line(
            (left + x, top, left + x, bottom),
            fill=_lerp_rgba(start_color, end_color, ratio),
        )


def _fit_font_for_hybrid_price(
    *,
    draw: Any,
    text: str,
    max_width: int,
    max_height: int,
    initial_size: int,
    min_size: int,
) -> Any:
    normalized = str(text or "").strip()
    for size in range(initial_size, min_size - 1, -4):
        font = composition._load_font(size, special_offer_id=None)
        bbox = draw.textbbox((0, 0), normalized, font=font, stroke_width=2)
        if bbox[2] - bbox[0] <= max_width and bbox[3] - bbox[1] <= max_height:
            return font
    return composition._load_font(min_size, special_offer_id=None)


def _draw_centered_text(
    *,
    draw: Any,
    box: composition.Box,
    text: str,
    font: Any,
    fill: tuple[int, int, int, int],
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    x = box[0] + ((box[2] - box[0]) - (bbox[2] - bbox[0])) // 2 - bbox[0]
    y = box[1] + ((box[3] - box[1]) - (bbox[3] - bbox[1])) // 2 - bbox[1]
    draw.text((x, y), text, font=font, fill=fill)


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    )


async def _get_current_key_art_binding(
    db: Any,
    *,
    special_offer_id: str,
) -> dict[str, Any] | None:
    async with _connection_scope(db) as conn:
        try:
            return await key_art_repo.get_current_key_art_binding(
                conn,
                special_offer_id=special_offer_id,
            )
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc


async def _load_course_source_bytes(
    db: Any,
    *,
    resolved_sources: Sequence[ResolvedSource],
) -> list[bytes]:
    media_rows = await _get_course_source_media_rows(
        db,
        media_asset_ids=[str(source.media_asset_id) for source in resolved_sources],
    )
    media_rows_by_id = {str(row["id"]): dict(row) for row in media_rows}

    source_bytes: list[bytes] = []
    for source in resolved_sources:
        media_row = media_rows_by_id.get(str(source.media_asset_id))
        if media_row is None:
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        playback_object_path = str(media_row.get("playback_object_path") or "").strip()
        if not playback_object_path:
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        source_bytes.append(
            await _download_course_source_bytes(
                playback_object_path=playback_object_path,
            )
        )

    if len(source_bytes) != len(resolved_sources):
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    return source_bytes


async def _get_course_source_media_rows(
    db: Any,
    *,
    media_asset_ids: Sequence[str],
) -> list[dict[str, Any]]:
    query = """
        select
            ma.id,
            ma.playback_object_path,
            ma.playback_format,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state
        from app.media_assets as ma
        where ma.id = any(%s::uuid[])
    """
    async with _connection_scope(db) as conn:
        try:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (list(media_asset_ids),))
                rows = await cur.fetchall()
        except PsycopgError as exc:
            raise _map_database_error(exc) from exc

    normalized_rows = [dict(row) for row in (rows or [])]
    if len(normalized_rows) != len(media_asset_ids):
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    for row in normalized_rows:
        if str(row.get("media_type") or "").strip() != "image":
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        if str(row.get("purpose") or "").strip() != "course_cover":
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        if str(row.get("state") or "").strip() != "ready":
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
    return normalized_rows


async def _download_course_source_bytes(*, playback_object_path: str) -> bytes:
    storage = get_storage_service(settings.media_public_bucket)
    try:
        signed = await storage.get_presigned_url(
            playback_object_path,
            ttl=max(60, int(settings.media_playback_url_ttl_seconds)),
            download=False,
        )
    except StorageObjectNotFoundError as exc:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        ) from exc
    except StorageServiceError as exc:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        ) from exc

    async with httpx.AsyncClient(
        timeout=storage_http_timeout(),
        limits=storage_http_limits(),
    ) as client:
        try:
            response = await client.get(signed.url)
        except httpx.HTTPError as exc:
            raise SpecialOfferDomainError(
                "special_offer_domain_unavailable",
                status_code=503,
            ) from exc

    if response.status_code == 404:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    if response.status_code >= 400:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if not response.content:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    return response.content


async def _download_key_art_source_bytes(playback_object_path: str) -> bytes:
    storage = get_storage_service(settings.media_public_bucket)
    try:
        signed = await storage.get_presigned_url(
            playback_object_path,
            ttl=max(60, int(settings.media_playback_url_ttl_seconds)),
            download=False,
        )
    except StorageObjectNotFoundError as exc:
        raise SpecialOfferDomainError(
            "key_art_source_not_ready", status_code=409
        ) from exc
    except StorageServiceError as exc:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        ) from exc

    async with httpx.AsyncClient(
        timeout=storage_http_timeout(),
        limits=storage_http_limits(),
    ) as client:
        try:
            response = await client.get(signed.url)
        except httpx.HTTPError as exc:
            raise SpecialOfferDomainError(
                "special_offer_domain_unavailable",
                status_code=503,
            ) from exc

    if response.status_code == 404:
        raise SpecialOfferDomainError("key_art_source_not_ready", status_code=409)
    if response.status_code >= 400:
        raise SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    if not response.content:
        raise SpecialOfferDomainError("key_art_source_not_ready", status_code=409)
    return response.content


def _cover_crop(source: Any, width: int, height: int) -> Any:
    source_width, source_height = source.size
    scale = max(width / source_width, height / source_height)
    resized = source.resize(
        (
            max(width, int(round(source_width * scale))),
            max(height, int(round(source_height * scale))),
        ),
    )
    left = max(0, (resized.width - width) // 2)
    top = max(0, (resized.height - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def _split_price_text(price_text: str) -> tuple[str, str]:
    parts = str(price_text or "").strip().split()
    if len(parts) <= 1:
        return str(price_text or "").strip(), ""
    return " ".join(parts[:-1]), parts[-1]


__all__ = [
    "compose_special_offer_hybrid_image_bytes",
    "create_special_offer_hybrid_composite",
]
