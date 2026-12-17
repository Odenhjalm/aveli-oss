from __future__ import annotations

from contextlib import asynccontextmanager
import inspect
from io import BytesIO
from pathlib import Path
from uuid import UUID

import pytest

from app.services import special_offer_composition_service as composition
from app.services import special_offer_composite_service as composite_service
from app.services import special_offer_hybrid_composite_service as hybrid_composition
from app.services import special_offer_source_resolution_service as source_resolution
from app.services.special_offer_source_resolution_service import ResolvedSource
from app.services.special_offers_service import SpecialOfferDomainError


def _source_png_bytes(color: tuple[int, int, int] = (28, 84, 120)) -> bytes:
    image_module = pytest.importorskip("PIL.Image")
    output = BytesIO()
    image = image_module.new("RGB", (180, 120), color)
    try:
        image.save(output, format="PNG")
    finally:
        image.close()
    return output.getvalue()


def _textured_source_png_bytes(color: tuple[int, int, int]) -> bytes:
    image_module = pytest.importorskip("PIL.Image")
    output = BytesIO()
    image = image_module.new("RGB", (180, 120), color)
    try:
        pixels = image.load()
        red, green, blue = color
        for y in range(120):
            for x in range(180):
                offset = ((x * 7 + y * 13) % 97) - 48
                pixels[x, y] = (red, green, max(0, min(255, blue + offset)))
        image.save(output, format="PNG")
    finally:
        image.close()
    return output.getvalue()


def _two_tone_source_png_bytes(
    left_color: tuple[int, int, int],
    right_color: tuple[int, int, int],
) -> bytes:
    image_module = pytest.importorskip("PIL.Image")
    draw_module = pytest.importorskip("PIL.ImageDraw")
    output = BytesIO()
    image = image_module.new("RGB", (180, 120), left_color)
    try:
        draw = draw_module.Draw(image)
        draw.rectangle((90, 0, 180, 120), fill=right_color)
        image.save(output, format="PNG")
    finally:
        image.close()
    return output.getvalue()


def _source(
    course_id: str,
    *,
    selected_position: int,
    group_position: int,
    color: tuple[int, int, int] = (28, 84, 120),
) -> composition.SpecialOfferCompositionSource:
    return composition.SpecialOfferCompositionSource(
        image_bytes=_source_png_bytes(color),
        course_id=course_id,
        selected_position=selected_position,
        group_position=group_position,
    )


def test_hero_selection_uses_highest_group_position() -> None:
    sources = [
        _source("course-1", selected_position=1, group_position=1),
        _source("course-2", selected_position=2, group_position=3),
        _source("course-3", selected_position=3, group_position=2),
    ]

    ordered = composition._ordered_visual_sources(sources)

    assert ordered[0].course_id == "course-2"
    assert [source.course_id for source in ordered[1:]] == ["course-3", "course-1"]


def test_hero_selection_tie_breaks_are_deterministic() -> None:
    sources = [
        _source("course-b", selected_position=2, group_position=3),
        _source("course-a", selected_position=1, group_position=3),
        _source("course-c", selected_position=1, group_position=2),
    ]

    ordered = composition._ordered_visual_sources(sources)

    assert [source.course_id for source in ordered] == [
        "course-a",
        "course-b",
        "course-c",
    ]


def test_layout_templates_for_one_to_five_courses_have_no_empty_cells() -> None:
    art_box = composition._ART_BOX
    art_width = art_box[2] - art_box[0]
    art_height = art_box[3] - art_box[1]
    for count in range(1, 6):
        layout = composition._layout_template(count)
        boxes = (layout.hero_box, *layout.support_boxes)

        assert len(boxes) == count
        assert len(layout.support_boxes) == count - 1
        assert layout.hero_box[0] >= art_box[0]
        assert layout.hero_box[1] >= art_box[1]
        assert layout.hero_box[2] <= art_box[2]
        assert layout.hero_box[3] <= art_box[3]
        assert layout.hero_box[0] == art_box[0]
        assert layout.hero_box[2] == art_box[2]
        assert layout.hero_box == art_box
        for box in boxes:
            assert box[2] > box[0]
            assert box[3] > box[1]
            assert box[0] >= art_box[0]
            assert box[1] >= art_box[1]
            assert box[2] <= art_box[2]
            assert box[3] <= art_box[3]
        for panel in layout.support_boxes:
            assert composition._box_contains(layout.hero_box, panel)
            assert panel[2] - panel[0] <= int(art_width * 0.43)
            assert panel[3] - panel[1] <= int(art_height * 0.66)
            assert panel[0] >= int(composition._CANVAS_WIDTH * 0.61)


def test_three_course_template_preserves_one_hero_two_support_hierarchy() -> None:
    layout = composition._layout_template(3)
    hero_area = _area(layout.hero_box)
    support_areas = [_area(box) for box in layout.support_boxes]

    assert len(layout.support_boxes) == 2
    assert hero_area > max(support_areas)
    assert layout.hero_box[0] == composition._ART_BOX[0]
    assert layout.hero_box[2] == composition._ART_BOX[2]
    assert all(
        composition._box_contains(layout.hero_box, panel)
        for panel in layout.support_boxes
    )
    assert min(support_areas) >= int(hero_area * 0.13)
    assert max(support_areas) <= int(hero_area * 0.18)
    overlap = layout.support_boxes[0][3] - layout.support_boxes[1][1]
    assert 0 < overlap <= 48
    assert layout.support_boxes[0][0] == layout.support_boxes[1][0]
    assert all(
        box[0] >= int(composition._CANVAS_WIDTH * 0.61) for box in layout.support_boxes
    )


def test_support_image_treatment_keeps_sources_visible_inside_card_surface() -> None:
    assert composition._SUPPORT_PANEL_IMAGE_OPACITY >= 0.95
    assert composition._SUPPORT_PANEL_IMAGE_OPACITY <= 1.0
    assert composition._SUPPORT_CARD_BORDER_FILL[3] <= 50
    assert composition._SUPPORT_CARD_BORDER_FILL[3] < composition._CARD_BORDER_FILL[3]
    assert composition._SUPPORT_CARD_SHADOW_FILL[3] > 0
    assert (
        composition._SUPPORT_CARD_BOTTOM_DIM[3] < composition._HERO_CARD_BOTTOM_DIM[3]
    )
    assert composition._SUPPORT_PANEL_EDGE_FADE >= 12
    assert composition._HERO_SHARPNESS > 1.0
    assert composition._HERO_CONTRAST > 1.0
    assert composition._SUPPORT_SHARPNESS > 1.0
    assert composition._HERO_FOCUS_OPACITY >= 0.65


def test_support_panel_mask_has_soft_edges_without_hiding_center() -> None:
    mask = composition._soft_rounded_panel_mask(
        width=420,
        height=320,
        radius=44,
        edge_fade=composition._SUPPORT_PANEL_EDGE_FADE,
    )
    try:
        center_alpha = mask.getpixel((210, 160))
        edge_alpha = mask.getpixel((8, 160))
        corner_alpha = mask.getpixel((2, 2))
    finally:
        mask.close()

    assert center_alpha >= 248
    assert 0 < edge_alpha < center_alpha
    assert corner_alpha < edge_alpha


def test_price_band_overlaps_imagery_and_is_not_detached_footer() -> None:
    layout = composition._layout_template(3)
    price_box = layout.price_band_box
    outer_box = composition._price_band_outer_box(price_box)
    price_width = price_box[2] - price_box[0]
    price_height = price_box[3] - price_box[1]
    image_overlap = layout.hero_box[3] - price_box[1]

    assert price_box[1] < layout.hero_box[3]
    assert price_box[3] > composition._COPY_VEIL_BOX[1]
    assert (
        outer_box[3]
        <= composition._ART_BOX[3] - composition._PRICE_ART_BOTTOM_SAFE_MARGIN
    )
    assert price_box[0] <= int(composition._CANVAS_WIDTH * 0.10)
    assert price_box[2] <= int(composition._CANVAS_WIDTH * 0.54)
    assert price_box[3] < composition._CANVAS_HEIGHT
    assert (
        int(composition._CANVAS_WIDTH * 0.42)
        <= price_width
        <= int(composition._CANVAS_WIDTH * 0.48)
    )
    assert 168 <= price_height <= 210
    assert image_overlap >= int((layout.hero_box[3] - layout.hero_box[1]) * 0.06)
    assert composition._box_contains(layout.price_safe_box, outer_box)
    assert composition._box_contains(
        (
            composition._OUTER_SAFE_MARGIN,
            composition._OUTER_SAFE_MARGIN,
            composition._CANVAS_WIDTH - composition._OUTER_SAFE_MARGIN,
            composition._CANVAS_HEIGHT - composition._OUTER_SAFE_MARGIN,
        ),
        outer_box,
    )
    assert price_box[1] > layout.title_safe_box[3]


def test_price_ribbon_render_has_gradient_glow_without_cinematic_slab() -> None:
    image_module = pytest.importorskip("PIL.Image")
    layout = composition._layout_template(3)
    price_box = layout.price_band_box
    outer_box = composition._price_band_outer_box(price_box)
    overlay = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    try:
        composition._draw_price_band(overlay=overlay, box=price_box)
        center_y = (price_box[1] + price_box[3]) // 2
        glow_pixel = overlay.getpixel((outer_box[0] + 10, center_y))
        left_pixel = overlay.getpixel((price_box[0] + 96, center_y))
        right_pixel = overlay.getpixel((price_box[2] - 96, center_y))
        left_fold_pixel = overlay.getpixel((price_box[0] - 24, center_y))
        right_fold_pixel = overlay.getpixel((price_box[2] + 24, center_y))
        corner_pixel = overlay.getpixel((price_box[0] + 8, price_box[1] + 8))
        center_pixel = overlay.getpixel(((price_box[0] + price_box[2]) // 2, center_y))
    finally:
        overlay.close()

    assert glow_pixel[3] > 0
    assert center_pixel[3] > 200
    assert center_pixel[3] > corner_pixel[3] + 60
    assert left_fold_pixel[3] >= 120
    assert right_fold_pixel[3] >= 120
    assert _rgb_distance(center_pixel[:3], left_fold_pixel[:3]) > 30
    assert _rgb_distance(center_pixel[:3], right_fold_pixel[:3]) > 30
    assert _rgb_distance(left_pixel[:3], right_pixel[:3]) > 60
    assert composition._box_contains(layout.price_safe_box, outer_box)


def test_authenticity_seal_and_title_safe_zones_are_stable() -> None:
    layout = composition._layout_template(3)
    signature = layout.brand_signature_box
    title_box = layout.title_safe_box

    assert title_box[0] >= composition._ART_BOX[0]
    assert title_box[1] >= composition._COPY_VEIL_BOX[1]
    assert title_box[3] < layout.price_band_box[1]
    assert title_box[3] <= composition._ART_BOX[3]
    assert title_box[0] >= composition._ART_BOX[0]
    signature_outer = composition._brand_signature_outer_box(signature)
    assert composition._box_contains(
        (
            composition._OUTER_SAFE_MARGIN,
            composition._OUTER_SAFE_MARGIN,
            composition._CANVAS_WIDTH - composition._OUTER_SAFE_MARGIN,
            composition._CANVAS_HEIGHT - composition._OUTER_SAFE_MARGIN,
        ),
        signature_outer,
    )
    assert composition._box_contains(layout.hero_box, signature)
    assert signature[0] < int(composition._CANVAS_WIDTH * 0.10)
    assert signature[1] < int(composition._CANVAS_HEIGHT * 0.14)
    assert 460 <= signature[2] - signature[0] <= 540
    assert 170 <= signature[3] - signature[1] <= 220


def test_brand_signature_renders_large_logo_mark_and_editorial_wordmark() -> None:
    image_module = pytest.importorskip("PIL.Image")
    layout = composition._layout_template(3)
    overlay = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    try:
        composition._draw_brand_signature(
            overlay=overlay,
            box=layout.brand_signature_box,
            special_offer_id="brand-signature-test",
        )
        signature = layout.brand_signature_box
        mark_probe = overlay.crop(
            (
                signature[0],
                signature[1],
                signature[0] + 210,
                signature[3],
            )
        )
        wordmark_probe = overlay.crop(
            (
                signature[0] + 220,
                signature[1],
                signature[2],
                signature[3],
            )
        )
        try:
            mark_pixels = list(mark_probe.getdata())
            wordmark_pixels = list(wordmark_probe.getdata())
            no_backing_samples = [
                overlay.getpixel((signature[0] + 20, signature[1] + 20)),
                overlay.getpixel((signature[2] - 20, signature[3] - 20)),
            ]
        finally:
            mark_probe.close()
            wordmark_probe.close()
    finally:
        overlay.close()

    assert any(
        pixel[3] >= 150 and pixel[1] >= 130 and pixel[2] >= 130 for pixel in mark_pixels
    )
    visible_logo_points = [
        index for index, pixel in enumerate(mark_pixels) if pixel[3] >= 150
    ]
    probe_width = 210
    xs = [index % probe_width for index in visible_logo_points]
    ys = [index // probe_width for index in visible_logo_points]
    assert max(xs) - min(xs) >= 118
    assert max(ys) - min(ys) >= 70
    assert max(xs) - min(xs) <= 200
    assert max(ys) - min(ys) <= 190
    assert any(
        pixel[3] >= 120 and pixel[0] >= 90 and pixel[2] >= 180
        for pixel in wordmark_pixels
    )
    assert all(
        not (
            sample[0] >= 230
            and sample[1] >= 230
            and sample[2] >= 230
            and sample[3] >= 90
        )
        for sample in no_backing_samples
    )
    source = Path(
        "backend/app/services/special_offer_composition_service.py"
    ).read_text(encoding="utf-8")
    assert '"AVELI"' not in source
    assert "_BRAND_SIGNATURE_PANEL_FILL" not in source
    assert "_BRAND_SIGNATURE_ACCENT_FILL" not in source
    assert "fill=(240, 255, 253" not in source


def test_title_tagline_text_plan_stays_inside_native_body_safe_zone() -> None:
    image_module = pytest.importorskip("PIL.Image")
    draw_module = pytest.importorskip("PIL.ImageDraw")
    layout = composition._layout_template(3)
    probe = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    try:
        draw = draw_module.Draw(probe, "RGBA")
        plan = composition._plan_title_tagline_text(
            draw=draw,
            product_title=(
                "Ett premiumerbjudande med flera kurser och tydlig kursresa"
            ),
            product_tagline="Begransat paket for en fokuserad start",
            safe_box=layout.title_safe_box,
            special_offer_id="text-plan-test",
        )
    finally:
        probe.close()

    assert plan.bounds is not None
    assert plan.bounds[0] >= layout.title_safe_box[0]
    assert plan.bounds[1] >= layout.title_safe_box[1]
    assert plan.bounds[2] <= layout.title_safe_box[2]
    assert plan.bounds[3] <= layout.title_safe_box[3]
    assert plan.bounds[1] >= composition._COPY_VEIL_BOX[1]
    assert plan.bounds[3] < layout.price_band_box[1]
    assert len(plan.runs) >= 2
    assert min(run.font.size for run in plan.runs) >= composition._TAGLINE_MIN_FONT_SIZE


def test_price_text_plan_is_dominant_and_inside_gradient_band() -> None:
    image_module = pytest.importorskip("PIL.Image")
    draw_module = pytest.importorskip("PIL.ImageDraw")
    layout = composition._layout_template(3)
    probe = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    try:
        draw = draw_module.Draw(probe, "RGBA")
        plan = composition._plan_price_text(
            draw=draw,
            price_amount_cents=24900,
            box=layout.price_band_box,
            special_offer_id="price-plan-test",
        )
    finally:
        probe.close()

    price_box = layout.price_band_box
    assert plan.text == "249 kr"
    assert plan.bounds[0] >= price_box[0]
    assert plan.bounds[1] >= price_box[1]
    assert plan.bounds[2] <= price_box[2]
    assert plan.bounds[3] <= price_box[3]
    assert plan.bounds[3] - plan.bounds[1] >= 98
    assert plan.font.size >= composition._PRICE_MIN_FONT_SIZE


def test_readability_and_card_polish_layers_are_present() -> None:
    assert composition._CARD_RADIUS >= 32
    assert composition._CARD_BORDER_FILL[3] > 0
    assert composition._SUPPORT_CARD_BORDER_FILL[3] < composition._CARD_BORDER_FILL[3]
    assert not hasattr(composition, "_SUPPORT_GROUP_ATMOSPHERE_FILL")
    assert not hasattr(composition, "_SUPPORT_GROUP_CONNECTOR_FILL")
    assert composition._ART_TOP_SCRIM[3] > 0
    assert composition._ART_BOTTOM_SCRIM[3] > 0
    assert not hasattr(composition, "_CARD_BODY_BOX")
    assert not hasattr(composition, "_CARD_BODY_TOP_FILL")
    assert not hasattr(composition, "_CARD_BODY_BOTTOM_FILL")
    assert not hasattr(composition, "_draw_card_body_panel")
    assert composition._COPY_VEIL_TOP_FILL[3] > 0
    assert composition._COPY_VEIL_BOTTOM_FILL[3] > composition._COPY_VEIL_TOP_FILL[3]
    assert _luminance(composition._COPY_VEIL_BOTTOM_FILL[:3]) > 210
    assert composition._HERO_CYAN_GLOW_FILL[3] > 0
    assert composition._HERO_LILAC_GLOW_FILL[3] > 0
    assert composition._HERO_WARM_GLOW_FILL[3] > 0
    assert composition._HERO_GLASS_TOP_FILL[3] > 0
    assert composition._HERO_GLASS_BOTTOM_FILL[3] > 0
    assert composition._SUPPORT_PANEL_GLOW_FILL[3] > 0
    assert composition._SUPPORT_PANEL_LILAC_GLOW_FILL[3] > 0
    assert composition._PRICE_BAND_BORDER_FILL[3] > 0
    assert composition._PRICE_BAND_GLOW_FILL[3] > 0
    assert composition._PRICE_BAND_BLOOM_FILL[3] > 0
    assert composition._PRICE_BAND_SHADOW_FILL[3] > 0
    assert not hasattr(composition, "_PRICE_BAND_SWEEP_SLANT")
    assert not hasattr(composition, "_WATERMARK_OPACITY")


def test_support_panels_are_deterministic_and_integrated_inside_hero() -> None:
    for count in range(2, 6):
        layout = composition._layout_template(count)
        panel_box = composition._support_panels_union_box(layout.support_boxes)

        assert composition._box_contains(layout.hero_box, panel_box)
        assert panel_box == composition._support_panels_union_box(layout.support_boxes)
        assert panel_box[0] <= min(box[0] for box in layout.support_boxes)
        assert panel_box[1] <= min(box[1] for box in layout.support_boxes)
        assert panel_box[2] >= max(box[2] for box in layout.support_boxes)
        assert panel_box[3] >= max(box[3] for box in layout.support_boxes)
        assert min(box[0] for box in layout.support_boxes) >= int(
            composition._CANVAS_WIDTH * 0.61
        )
        assert max(box[2] for box in layout.support_boxes) <= composition._ART_BOX[2]
        if len(layout.support_boxes) > 1:
            for upper, lower in zip(
                layout.support_boxes,
                layout.support_boxes[1:],
                strict=False,
            ):
                vertical_overlap = min(upper[3], lower[3]) - max(
                    upper[1],
                    lower[1],
                )
                horizontal_overlap = min(upper[2], lower[2]) - max(
                    upper[0],
                    lower[0],
                )
                if vertical_overlap > 0 and horizontal_overlap > 0:
                    assert vertical_overlap <= 48


def test_cinematic_lighting_layers_are_deterministic_and_integrated() -> None:
    image_module = pytest.importorskip("PIL.Image")
    layout = composition._layout_template(3)
    overlay = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    repeated = image_module.new("RGBA", composition._CANVAS_SIZE, (0, 0, 0, 0))
    try:
        composition._draw_hero_cinematic_lighting(overlay=overlay, layout=layout)
        composition._draw_hero_cinematic_lighting(overlay=repeated, layout=layout)

        hero_cyan = overlay.getpixel(
            (layout.hero_box[0] + 110, layout.hero_box[1] + 80)
        )
        hero_lilac = overlay.getpixel(
            (layout.hero_box[2] - 180, layout.hero_box[1] + 420)
        )
        hero_warm = overlay.getpixel(
            (
                (layout.hero_box[0] + layout.hero_box[2]) // 2,
                layout.hero_box[1] + 280,
            )
        )
        hero_bottom_fade = overlay.getpixel(
            (
                (layout.hero_box[0] + layout.hero_box[2]) // 2,
                layout.hero_box[3] - 60,
            )
        )
        support_glow = overlay.getpixel(
            (
                layout.support_boxes[0][0] - 10,
                (layout.support_boxes[0][1] + layout.support_boxes[0][3]) // 2,
            )
        )
    finally:
        overlay_bytes = overlay.tobytes()
        repeated_bytes = repeated.tobytes()
        overlay.close()
        repeated.close()

    assert repeated_bytes == overlay_bytes
    assert hero_cyan[3] >= 36
    assert hero_lilac[3] >= 32
    assert hero_warm[3] >= 30
    assert hero_bottom_fade[3] >= 24
    assert support_glow[3] >= 24


def test_background_gradient_is_deterministic_and_not_flat_purple() -> None:
    background = composition._create_background()
    repeated = composition._create_background()
    try:
        assert repeated.tobytes() == background.tobytes()

        top_left = background.getpixel((0, 0))
        top_right = background.getpixel((composition._CANVAS_WIDTH - 1, 0))
        bottom_left = background.getpixel((0, composition._CANVAS_HEIGHT - 1))
        bottom_right = background.getpixel(
            (composition._CANVAS_WIDTH - 1, composition._CANVAS_HEIGHT - 1)
        )

        assert top_left[1] > bottom_left[1]
        assert top_left[2] > bottom_left[2]
        assert _rgb_distance(top_left, top_right) > 10
        assert _rgb_distance(bottom_left, bottom_right) > 20
        assert _rgb_distance(top_left, bottom_right) > 100
        assert bottom_left != bottom_right
    finally:
        background.close()
        repeated.close()


def test_cover_crop_centering_uses_deterministic_portrait_focal_bias() -> None:
    assert composition._cover_crop_centering(
        source_size=(900, 1400),
        target_size=(900, 900),
    ) == (0.5, 0.43)
    assert composition._cover_crop_centering(
        source_size=(1200, 1400),
        target_size=(900, 900),
    ) == (0.5, 0.46)
    assert composition._cover_crop_centering(
        source_size=(1200, 900),
        target_size=(900, 900),
    ) == (0.5, 0.5)


@pytest.mark.anyio("asyncio")
async def test_composed_output_has_stable_dimensions_gradient_band_and_no_footer() -> (
    None
):
    image_module = pytest.importorskip("PIL.Image")
    sources = [
        _source("course-1", selected_position=1, group_position=1, color=(30, 80, 130)),
        _source("course-2", selected_position=2, group_position=2, color=(80, 30, 120)),
        _source(
            "course-3", selected_position=3, group_position=3, color=(20, 130, 125)
        ),
    ]
    image_bytes = await composition.compose_special_offer_image(
        sources=sources,
        price_amount_cents=24900,
        product_title="Premiumerbjudande",
        product_tagline="Starta idag",
        special_offer_id="v2-test",
    )
    repeated_bytes = await composition.compose_special_offer_image(
        sources=sources,
        price_amount_cents=24900,
        product_title="Premiumerbjudande",
        product_tagline="Starta idag",
        special_offer_id="v2-test",
    )

    assert repeated_bytes == image_bytes
    with image_module.open(BytesIO(image_bytes)) as image:
        assert image.size == (composition._CANVAS_WIDTH, composition._CANVAS_HEIGHT)
        left_sample = image.getpixel((180, 820))
        right_sample = image.getpixel((1200, 760))
        veil_sample = image.getpixel((520, 860))
        footer_sample = image.getpixel((800, 960))

    assert _rgb_distance(left_sample, right_sample) > 35
    assert veil_sample != left_sample
    assert _luminance(veil_sample) > 95
    assert not _is_dark_navy(veil_sample)
    assert footer_sample != (255, 255, 255)
    assert footer_sample != (0, 0, 0)


@pytest.mark.anyio("asyncio")
async def test_composed_output_has_no_dark_navy_lower_body_block() -> None:
    image_module = pytest.importorskip("PIL.Image")
    sources = [
        _source("course-1", selected_position=1, group_position=1, color=(8, 18, 38)),
        _source("course-2", selected_position=2, group_position=2, color=(16, 28, 56)),
        _source("course-3", selected_position=3, group_position=3, color=(14, 24, 52)),
    ]

    image_bytes = await composition.compose_special_offer_image(
        sources=sources,
        price_amount_cents=24900,
        product_title="Premiumerbjudande",
        product_tagline="Tre kurser i ett paket",
        special_offer_id="no-dark-body-test",
    )

    with image_module.open(BytesIO(image_bytes)) as image:
        lower_samples = [
            image.getpixel((180, 820)),
            image.getpixel((520, 860)),
            image.getpixel((910, 850)),
        ]

    assert all(_luminance(sample) > 82 for sample in lower_samples)
    assert not any(_is_dark_navy(sample) for sample in lower_samples)


@pytest.mark.anyio("asyncio")
async def test_three_course_output_visibly_represents_all_selected_images() -> None:
    image_module = pytest.importorskip("PIL.Image")
    hero_color = (34, 188, 132)
    support_one_color = (224, 48, 164)
    support_two_color = (42, 92, 232)
    sources = [
        _source(
            "support-two",
            selected_position=1,
            group_position=1,
            color=support_two_color,
        ),
        _source(
            "hero",
            selected_position=2,
            group_position=3,
            color=hero_color,
        ),
        _source(
            "support-one",
            selected_position=3,
            group_position=2,
            color=support_one_color,
        ),
    ]
    layout = composition._layout_template(3)

    image_bytes = await composition.compose_special_offer_image(
        sources=sources,
        price_amount_cents=24900,
        product_title="Premiumerbjudande",
        product_tagline="Tre kurser i ett paket",
        special_offer_id="three-image-visibility-test",
    )
    repeated_bytes = await composition.compose_special_offer_image(
        sources=sources,
        price_amount_cents=24900,
        product_title="Premiumerbjudande",
        product_tagline="Tre kurser i ett paket",
        special_offer_id="three-image-visibility-test",
    )

    assert repeated_bytes == image_bytes
    with image_module.open(BytesIO(image_bytes)) as image:
        assert image.size == composition._CANVAS_SIZE
        hero_sample = image.getpixel((800, 330))
        support_one_sample = image.getpixel(_box_center(layout.support_boxes[0]))
        support_two_sample = image.getpixel(_box_center(layout.support_boxes[1]))
        price_sample = image.getpixel(_box_center(layout.price_band_box))
        signature_crop = image.crop(layout.brand_signature_box)
        try:
            signature_pixels = list(signature_crop.getdata())
        finally:
            signature_crop.close()

    assert _rgb_distance(hero_sample, hero_color) < _rgb_distance(
        hero_sample, support_one_color
    )
    assert _rgb_distance(hero_sample, hero_color) < _rgb_distance(
        hero_sample, support_two_color
    )
    assert _rgb_distance(support_one_sample, support_one_color) < _rgb_distance(
        support_one_sample, hero_color
    )
    assert _rgb_distance(support_two_sample, support_two_color) < _rgb_distance(
        support_two_sample, hero_color
    )
    assert _rgb_distance(support_one_sample, support_two_sample) > 80
    assert _rgb_distance(hero_sample, support_one_sample) > 80
    assert _rgb_distance(hero_sample, support_two_sample) > 80
    assert max(price_sample) >= 140
    assert any(pixel[1] >= 120 and pixel[2] >= 120 for pixel in signature_pixels)


@pytest.mark.anyio("asyncio")
async def test_five_course_output_keeps_every_selected_image_visible() -> None:
    image_module = pytest.importorskip("PIL.Image")
    hero_color = (44, 186, 144)
    support_colors = [
        (226, 72, 168),
        (70, 94, 230),
        (226, 160, 42),
        (104, 214, 72),
    ]
    sources = [
        _source(
            f"support-{index}",
            selected_position=index,
            group_position=index,
            color=color,
        )
        for index, color in enumerate(reversed(support_colors), start=1)
    ]
    sources.append(
        _source(
            "hero",
            selected_position=5,
            group_position=5,
            color=hero_color,
        )
    )
    layout = composition._layout_template(5)

    image_bytes = await composition.compose_special_offer_image(
        sources=sources,
        price_amount_cents=459900,
        product_title="Premiumerbjudande",
        product_tagline="Fem kurser i ett paket",
        special_offer_id="five-image-visibility-test",
    )

    with image_module.open(BytesIO(image_bytes)) as image:
        assert image.size == composition._CANVAS_SIZE
        samples = [image.getpixel(_box_center(box)) for box in layout.support_boxes]

    for sample, expected_color in zip(samples, support_colors, strict=True):
        assert _rgb_distance(sample, expected_color) < 210
    for index, sample in enumerate(samples):
        for other in samples[index + 1 :]:
            assert _rgb_distance(sample, other) > 20


def test_hybrid_editorial_layout_keeps_source_art_clear() -> None:
    for count in range(1, 6):
        layout = hybrid_composition._hybrid_layout(count)
        assert layout.support_boxes == ()
        assert layout.brand_signature_box[2] - layout.brand_signature_box[0] <= 540
        assert layout.title_safe_box[2] - layout.title_safe_box[0] >= 620
        assert layout.price_band_box[2] - layout.price_band_box[0] >= 820
        assert 160 <= layout.price_band_box[3] - layout.price_band_box[1] <= 180
        assert layout.price_band_box[1] >= 720


def test_hybrid_compositor_invokes_stage_06_editorial_path() -> None:
    compositor_source = inspect.getsource(
        hybrid_composition.compose_special_offer_hybrid_image_bytes
    )

    assert "ImageEnhance.Sharpness" in compositor_source
    assert "_draw_hybrid_source_art_atmosphere" in compositor_source
    assert "_apply_hybrid_editorial_overlays" in compositor_source


@pytest.mark.anyio("asyncio")
async def test_hybrid_output_uses_stage_06_editorial_layers() -> None:
    image_module = pytest.importorskip("PIL.Image")
    source_art_color = (42, 96, 138)
    hero_color = (34, 188, 132)
    support_one_color = (224, 48, 164)
    support_two_color = (42, 92, 232)
    sources = [
        _source(
            "support-two",
            selected_position=1,
            group_position=1,
            color=support_two_color,
        ),
        _source(
            "hero",
            selected_position=2,
            group_position=3,
            color=hero_color,
        ),
        _source(
            "support-one",
            selected_position=3,
            group_position=2,
            color=support_one_color,
        ),
    ]

    image_bytes = hybrid_composition.compose_special_offer_hybrid_image_bytes(
        source_art_bytes=_textured_source_png_bytes(source_art_color),
        sources=sources,
        price_amount_cents=459900,
        price_currency="sek",
        product_title="Tarot & Meditation",
        product_tagline="Din resa till klarhet",
        special_offer_id="hybrid-editorial-test",
    )
    repeated_bytes = hybrid_composition.compose_special_offer_hybrid_image_bytes(
        source_art_bytes=_textured_source_png_bytes(source_art_color),
        sources=sources,
        price_amount_cents=459900,
        price_currency="sek",
        product_title="Tarot & Meditation",
        product_tagline="Din resa till klarhet",
        special_offer_id="hybrid-editorial-test",
    )

    assert repeated_bytes == image_bytes
    with image_module.open(BytesIO(image_bytes)) as image:
        assert image.size == (
            hybrid_composition.LANDSCAPE_LUXURY_HYBRID_V1.output_width,
            hybrid_composition.LANDSCAPE_LUXURY_HYBRID_V1.output_height,
        )
        layout = hybrid_composition._hybrid_layout(3)
        price_sample = image.getpixel(_box_center(layout.price_band_box))
        title_delta = _max_sampled_rgb_distance(
            image,
            layout.title_safe_box,
            source_art_color,
        )
        brand_delta = _max_sampled_rgb_distance(
            image,
            layout.brand_signature_box,
            source_art_color,
        )
        copy_veil_delta = _max_sampled_rgb_distance(
            image,
            hybrid_composition._HYBRID_COPY_VEIL_BOX,
            source_art_color,
        )

    assert _rgb_distance(price_sample, source_art_color) > 120
    assert title_delta > 90
    assert brand_delta > 70
    assert copy_veil_delta > 90


@pytest.mark.parametrize("course_count", range(1, 6))
def test_hybrid_output_does_not_paste_course_cover_thumbnails(course_count) -> None:
    source_art = _textured_source_png_bytes((42, 96, 138))

    def render(cover_color):
        return hybrid_composition.compose_special_offer_hybrid_image_bytes(
            source_art_bytes=source_art,
            sources=[
                _source(
                    str(index),
                    selected_position=index,
                    group_position=index,
                    color=cover_color,
                )
                for index in range(1, course_count + 1)
            ],
            price_amount_cents=459900,
            price_currency="sek",
            product_title="Healingterapeut",
            product_tagline="Tre steg till din utbildning",
        )

    # Changing every cover must leave the complete final raster unchanged.
    # Covers influence the AI source art upstream, never pasted output pixels.
    assert render((255, 0, 0)) == render((0, 255, 0))


@pytest.mark.anyio("asyncio")
async def test_hybrid_source_art_preserves_cinematic_detail_contrast() -> None:
    image_module = pytest.importorskip("PIL.Image")
    sources = [
        _source("support-two", selected_position=1, group_position=1),
        _source("hero", selected_position=2, group_position=3, color=(34, 188, 132)),
        _source("support-one", selected_position=3, group_position=2),
    ]

    image_bytes = hybrid_composition.compose_special_offer_hybrid_image_bytes(
        source_art_bytes=_two_tone_source_png_bytes(
            (76, 58, 104),
            (224, 160, 88),
        ),
        sources=sources,
        price_amount_cents=459900,
        price_currency="sek",
        product_title="Tarot & Meditation",
        product_tagline="Din resa till klarhet",
        special_offer_id="hybrid-source-art-contrast-test",
    )

    with image_module.open(BytesIO(image_bytes)) as image:
        dark_detail_sample = image.getpixel((724, 600))
        warm_detail_sample = image.getpixel((862, 600))

    assert _rgb_distance(dark_detail_sample, (76, 58, 104)) < 18
    assert _rgb_distance(warm_detail_sample, (224, 160, 88)) < 32
    assert _rgb_distance(dark_detail_sample, warm_detail_sample) > 42
    assert _luminance(warm_detail_sample) > _luminance(dark_detail_sample)


@pytest.mark.anyio("asyncio")
async def test_missing_or_invalid_group_position_fails_closed() -> None:
    with pytest.raises(SpecialOfferDomainError) as exc_info:
        await composition.compose_special_offer_image(
            sources=[
                {
                    "image_bytes": _source_png_bytes(),
                    "course_id": "course-1",
                    "selected_position": 1,
                    "group_position": None,
                }
            ],
            price_amount_cents=1900,
            product_title="Premiumerbjudande",
        )

    assert exc_info.value.code == "special_offer_source_invalid_group_position"


@pytest.mark.anyio("asyncio")
async def test_product_title_is_required_before_compositor_output() -> None:
    with pytest.raises(SpecialOfferDomainError) as exc_info:
        await composition.compose_special_offer_image(
            sources=[_source("course-1", selected_position=1, group_position=1)],
            price_amount_cents=1900,
            product_title=" ",
        )

    assert exc_info.value.code == "product_title_required"


def test_composite_service_builds_compositor_sources_with_group_position() -> None:
    resolved = [
        ResolvedSource(
            course_id=UUID("00000000-0000-0000-0000-000000000001"),
            position=2,
            group_position=3,
            media_asset_id=UUID("00000000-0000-0000-0000-000000000101"),
        )
    ]

    sources = composite_service._build_composition_sources(
        source_bytes=[b"image-bytes"],
        resolved_sources=resolved,
    )

    assert sources == [
        composition.SpecialOfferCompositionSource(
            image_bytes=b"image-bytes",
            course_id="00000000-0000-0000-0000-000000000001",
            selected_position=2,
            group_position=3,
        )
    ]


@pytest.mark.anyio("asyncio")
async def test_source_resolution_returns_backend_owned_group_position(
    monkeypatch,
) -> None:
    @asynccontextmanager
    async def fake_connection_scope(db):
        yield object()

    async def fake_get_special_offer_with_courses(conn, special_offer_id):
        return {
            "courses": [
                {
                    "course_id": UUID("00000000-0000-0000-0000-000000000001"),
                    "position": 1,
                }
            ]
        }

    async def fake_fetch_course_cover_rows(conn, *, ordered_course_ids):
        assert ordered_course_ids == ["00000000-0000-0000-0000-000000000001"]
        return [
            {
                "course_id": UUID("00000000-0000-0000-0000-000000000001"),
                "group_position": 4,
                "cover_media_id": UUID("00000000-0000-0000-0000-000000000101"),
                "media_asset_id": UUID("00000000-0000-0000-0000-000000000101"),
                "media_type": "image",
                "purpose": "course_cover",
                "state": "ready",
            }
        ]

    monkeypatch.setattr(source_resolution, "_connection_scope", fake_connection_scope)
    monkeypatch.setattr(
        source_resolution.special_offers_repo,
        "get_special_offer_with_courses",
        fake_get_special_offer_with_courses,
    )
    monkeypatch.setattr(
        source_resolution,
        "_fetch_course_cover_rows",
        fake_fetch_course_cover_rows,
    )

    sources = await source_resolution.resolve_special_offer_sources(
        object(),
        UUID("00000000-0000-0000-0000-000000000201"),
    )

    assert sources[0].group_position == 4


def test_compositor_v2_has_no_old_grid_or_footer_fallback() -> None:
    source = Path(
        "backend/app/services/special_offer_composition_service.py"
    ).read_text(encoding="utf-8")

    assert "GRID_SPECS" not in source
    assert "_layout_boxes" not in source
    assert "_BOTTOM_BAND_HEIGHT" not in source
    assert "_PRICE_BAND_FILL" not in source
    assert "_SUPPORT_GROUP_" not in source
    assert "_SUPPORT_FRAGMENT" not in source
    assert "_CARD_BODY" not in source
    assert "_draw_card_body_panel" not in source
    assert "_PRICE_BAND_SWEEP_SLANT" not in source
    assert "_PRICE_BAND_BEAM" not in source
    assert "_WATERMARK_OPACITY" not in source
    assert "_paste_course_card" not in source
    assert "_draw_title_panel" not in source


def _area(box: tuple[int, int, int, int]) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def _box_center(box: tuple[int, int, int, int]) -> tuple[int, int]:
    return ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)


def _max_sampled_rgb_distance(
    image,
    box: tuple[int, int, int, int],
    expected: tuple[int, int, int],
    *,
    step: int = 41,
) -> int:
    left, top, right, bottom = box
    distances: list[int] = []
    for y in range(top, bottom, step):
        for x in range(left, right, step):
            distances.append(_rgb_distance(image.getpixel((x, y)), expected))
    distances.append(_rgb_distance(image.getpixel(_box_center(box)), expected))
    return max(distances)


def _luminance(color: tuple[int, int, int]) -> float:
    red, green, blue = (int(channel) for channel in color)
    return (0.2126 * red) + (0.7152 * green) + (0.0722 * blue)


def _is_dark_navy(color: tuple[int, int, int]) -> bool:
    red, green, blue = (int(channel) for channel in color)
    return _luminance(color) < 78 and blue > red + 18 and blue > green - 8


def _rgb_distance(left: tuple[int, int, int], right: tuple[int, int, int]) -> int:
    return sum(abs(int(a) - int(b)) for a, b in zip(left, right, strict=True))
