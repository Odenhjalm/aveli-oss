from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping

PROMPT_TEMPLATE_VERSION = "special_offer_key_art_prompt_v6"

_SYSTEM_TEMPLATE = """
Create Stage 1 AI-assisted luxury cinematic campaign composition for an Aveli
Special Offer. This must feel like a finished premium streaming fantasy poster,
AAA campaign composition, and luxury spiritual editorial key image fused into
one emotionally iconic scene. The image is governed source art only: one
integrated campaign/world composition, never the final commerce layout.

Make the scene protagonist-led. Stage one emotionally dominant human protagonist
as the visual anchor, with expressive posture or gesture, sacred transformation
energy, and a clear emotional passage from the semantic evidence below. Build a
complete foreground, midground, and background world around the protagonist so
the image reads as cinematic storytelling, not safe ambience, UI-layered collage,
course-card assembly, or abstract wallpaper.

The source art must carry the emotional, cinematic, and compositional richness
before deterministic backend finishing. It should already feel like intentional
luxury campaign art when viewed alone: iconic hero, coherent world, symbolic
story action, premium lighting, and rich narrative detail on the right. Reserve
the left/lower copy area as a calm physical surface within the scene. A softly
lit wall is an intentional part of this composition, not missing artwork.

Use only the backend-owned semantic fields and governed course-cover image
references below as art-direction evidence. Convert motifs, archetypes, and
course-cover visual cues into physical scene elements, ritual objects,
environmental symbols, costume/gesture cues, and atmospheric story details.
Do not imitate any living artist or protected style.
""".strip()

_NEGATIVE_TEMPLATE = """
No text. No numbers. No currency. No logo. No Aveli mark. No UI. No product
mockup. No sticker. No button. No checkout. No website screenshot. No living
artist imitation. No medical, spiritual, or financial guarantees. No unsafe,
explicit, hateful, violent, or off-brand imagery. No generic stock-photo
meditation scene. No decorative wallpaper. No empty mist background covering
the whole image. No uniformly featureless whole-image gradient. No low-detail
glow cloud in place of the subject. No washed-out pastel haze over the hero. No
floating app-card composition. No collage layout. No overlaid course-cover panels.
No system-built dashboard look. No bland wellness poster.
No faces, props, candles, foliage, architecture, sparkles, light beams, sharp
edges, or busy patterns in the reserved left/lower copy area.
""".strip()

_PROMPT_SECTION_LABELS = (
    "Campaign-art mandate",
    "Source-art dominance rule",
    "Copy-safe background requirement",
    "Course-cover image references",
    "Reference integration rule",
    "Deterministic commerce boundary",
    "Offer semantic theme",
    "Emotional tagline context",
    "Course semantic evidence",
    "Learning outcomes to visualize",
    "Transformation direction",
    "Emotional tone",
    "Symbolic motifs",
    "Archetypal direction",
    "Hero scene direction",
    "Hero focus hierarchy",
    "Cinematic worldbuilding direction",
    "Atmosphere direction",
    "Composition intent",
    "Negative-space intent",
    "Palette direction",
    "Lighting and color direction",
    "Anti-wallpaper constraints",
    "Excluded motifs",
)
_CAMPAIGN_ART_MANDATE = (
    "Luxury cinematic fantasy campaign art, not background ambience. The final "
    "image must have a memorable protagonist, symbolic story action, premium "
    "editorial drama, and enough world detail to feel intentionally directed."
)
_SOURCE_ART_DOMINANCE_TEMPLATE = (
    "The AI source art must carry the emotional experience, fantasy "
    "worldbuilding, symbolic storytelling, visual pacing, and premium detail "
    "on the right. Do not assume a later compositor will create cinematic richness. "
    "The backend will only finish commerce calmly, so the generated image must "
    "stand on its own as coherent luxury campaign artwork."
)
_COPY_BACKGROUND_TEMPLATE = (
    "This source image will receive dark brown logo/title/tagline/price overlays "
    "from the backend. Reserve the left 52% of the image, from top to bottom, "
    "as an uninterrupted, softly lit warm ivory or cream matte plaster wall "
    "with only fine, low-contrast texture and even brightness. Prefer a real "
    "wall integrated naturally into the room or setting, like an editorial "
    "photograph with a quiet wall beside the subject. Extend this calm surface "
    "across the lower-left 60% at 68-92% of image height for the price. Keep "
    "people, faces, hands, ritual props, candles, foliage, detailed architecture, "
    "horizons, sparkling particles and high-contrast light beams outside these "
    "regions. Place the hero and all detailed action on the right, beyond 60% "
    "of image width. The copy area must already be quiet in the generated art; "
    "do not rely on later blur, a translucent overlay or text outlines to fix "
    "a busy background. Do not draw text, a blank graphic rectangle, a UI panel "
    "or a visible boundary around the copy area. This placement requirement "
    "takes priority over reference motifs and requests for visual density."
)
_REFERENCE_INTEGRATION_TEMPLATE = (
    "Use the provided course-cover image references as governed visual inputs "
    "for palette, symbolic motifs, material detail, ritual props, environment, "
    "and protagonist/world cues. Integrate their strongest ideas into one "
    "continuous campaign artwork. Do not paste the course covers as cards, "
    "screens, panels, thumbnails, or a visible collage."
)
_DETERMINISTIC_COMMERCE_BOUNDARY_TEMPLATE = (
    "Stage 2 backend finishing will deterministically add title hierarchy, "
    "Aveli branding, bullets, pricing, readability, metadata, and currentness. "
    "The AI image must not render readable commerce text, logo, price, numbers, "
    "currency, buttons, checkout semantics, or UI layout."
)
_HERO_FOCUS_TEMPLATE = (
    "One emotionally dominant human protagonist is the focal identity. Keep the "
    "hero readable at first glance on the right, beyond 60% of image width, framed "
    "with expressive posture, meaningful gesture, refined costume/silhouette, "
    "and transformation energy tied to the semantic themes. Avoid anonymous "
    "silhouettes, tiny figures, and generic wellness posing."
)
_WORLD_BUILDING_TEMPLATE = (
    "Build a coherent fantasy-spiritual environment with layered foreground "
    "ritual objects, midground hero action, and background symbolic architecture "
    "or landscape on the right. Use motifs as concrete story evidence, not "
    "decoration. Concentrate cinematic depth cues, premium material detail, "
    "and narrative density on the right, outside the calm copy area. The "
    "scene should feel discovered inside one cinematic world, never assembled "
    "from panels, UI layers, or course-cover collage."
)
_LIGHTING_TEMPLATE = (
    "Use warm gold cinematic key light, cyan and lilac luxury accents, elegant "
    "contrast, volumetric depth, selective bloom, rim light on the protagonist, "
    "and controlled shadow detail on the hero/right side. Light the ivory "
    "left wall evenly and softly, without bright flares or strong shadows "
    "behind the copy. Avoid pale fog and washed-out lighting over the hero."
)
_ANTI_WALLPAPER_TEMPLATE = (
    "Do not make a generic spiritual atmosphere, abstract ambience, soft empty "
    "wallpaper, smooth AI background, decorative mist field, or stock meditation "
    "poster. These whole-image exclusions do not forbid a simple matte wall "
    "in the left/lower copy area. Keep the hero and right-hand world emotionally "
    "rich; the quiet, evenly lit left wall is essential to the finished "
    "campaign composition and must not be filled with decorative detail."
)
_FINAL_TEMPLATE_INSTRUCTION = (
    "Generate one luxury cinematic fantasy campaign-art source image. Backend "
    "commerce finishing will add all title, logo, bullets, price, readability, "
    "metadata, and currentness; the AI must provide only protagonist-led "
    "integrated campaign/world composition that already carries the cinematic "
    "richness on the right. Keep the reserved left/lower wall calm and clear "
    "for the backend's dark text, even when semantic evidence or references "
    "contain busy scenery or detailed objects."
)


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtPromptBundle:
    template_version: str
    template_hash: str
    prompt_text: str
    negative_prompt: str


def build_special_offer_key_art_prompt(
    key_art_input: Any,
) -> SpecialOfferKeyArtPromptBundle:
    payload = key_art_input.payload
    semantic_world = _mapping(payload.get("semantic_world"))
    product_semantics = _mapping(payload.get("product_semantics"))
    reference_manifest = _mapping(payload.get("course_cover_reference_manifest"))
    offer_theme = (
        _safe_line(semantic_world.get("offer_theme_summary"))
        or _safe_line(product_semantics.get("offer_theme_summary"))
        or _safe_line(payload.get("product_title"))
        or "Aveli Special Offer"
    )
    product_tagline = _safe_line(payload.get("product_tagline"))

    prompt_lines = [
        _SYSTEM_TEMPLATE,
        "",
        f"Campaign-art mandate: {_CAMPAIGN_ART_MANDATE}",
        f"Source-art dominance rule: {_SOURCE_ART_DOMINANCE_TEMPLATE}",
        f"Copy-safe background requirement: {_COPY_BACKGROUND_TEMPLATE}",
    ]
    reference_lines = _reference_manifest_lines(reference_manifest)
    if reference_lines:
        prompt_lines.append("Course-cover image references:")
        prompt_lines.extend(f"- {line}" for line in reference_lines)
    prompt_lines.append(
        f"Reference integration rule: {_REFERENCE_INTEGRATION_TEMPLATE}"
    )
    prompt_lines.append(
        f"Deterministic commerce boundary: {_DETERMINISTIC_COMMERCE_BOUNDARY_TEMPLATE}"
    )
    prompt_lines.append(f"Offer semantic theme: {offer_theme}")
    if product_tagline:
        prompt_lines.append(f"Emotional tagline context: {product_tagline}")
    _append_section(
        prompt_lines,
        "Course semantic evidence",
        semantic_world.get("course_theme_summaries"),
    )
    _append_section(
        prompt_lines,
        "Learning outcomes to visualize",
        semantic_world.get("learning_outcomes"),
    )
    _append_section(
        prompt_lines,
        "Transformation direction",
        semantic_world.get("transformation_promises"),
    )
    emotional_tone = _safe_line(semantic_world.get("emotional_tone"))
    if emotional_tone:
        prompt_lines.append(f"Emotional tone: {emotional_tone}")
    _append_section(
        prompt_lines, "Symbolic motifs", semantic_world.get("visual_motifs")
    )
    _append_section(
        prompt_lines,
        "Archetypal direction",
        semantic_world.get("symbolic_archetypes"),
    )
    hero_scene = _safe_line(semantic_world.get("hero_scene_direction"))
    if hero_scene:
        prompt_lines.append(f"Hero scene direction: {hero_scene}")
    prompt_lines.append(f"Hero focus hierarchy: {_HERO_FOCUS_TEMPLATE}")
    prompt_lines.append(
        f"Cinematic worldbuilding direction: {_WORLD_BUILDING_TEMPLATE}"
    )
    atmosphere = _safe_line(semantic_world.get("atmosphere_direction"))
    if atmosphere:
        prompt_lines.append(f"Atmosphere direction: {atmosphere}")
    _append_section(
        prompt_lines,
        "Composition intent",
        semantic_world.get("composition_intent"),
    )
    _append_section(
        prompt_lines,
        "Negative-space intent",
        semantic_world.get("negative_space_intent"),
    )
    _append_section(
        prompt_lines,
        "Palette direction",
        semantic_world.get("palette_direction"),
    )
    prompt_lines.append(f"Lighting and color direction: {_LIGHTING_TEMPLATE}")
    prompt_lines.append(f"Anti-wallpaper constraints: {_ANTI_WALLPAPER_TEMPLATE}")
    _append_section(
        prompt_lines,
        "Excluded motifs",
        semantic_world.get("excluded_motifs"),
    )
    prompt_lines.append(_FINAL_TEMPLATE_INSTRUCTION)

    return SpecialOfferKeyArtPromptBundle(
        template_version=PROMPT_TEMPLATE_VERSION,
        template_hash=hash_prompt_template(),
        prompt_text="\n".join(prompt_lines),
        negative_prompt=_NEGATIVE_TEMPLATE,
    )


def hash_prompt_template() -> str:
    encoded = (
        f"{PROMPT_TEMPLATE_VERSION}\n"
        f"{_SYSTEM_TEMPLATE}\n---\n"
        f"{_prompt_section_template()}\n---\n"
        f"{_CAMPAIGN_ART_MANDATE}\n---\n"
        f"{_SOURCE_ART_DOMINANCE_TEMPLATE}\n---\n"
        f"{_COPY_BACKGROUND_TEMPLATE}\n---\n"
        f"{_REFERENCE_INTEGRATION_TEMPLATE}\n---\n"
        f"{_DETERMINISTIC_COMMERCE_BOUNDARY_TEMPLATE}\n---\n"
        f"{_HERO_FOCUS_TEMPLATE}\n---\n"
        f"{_WORLD_BUILDING_TEMPLATE}\n---\n"
        f"{_LIGHTING_TEMPLATE}\n---\n"
        f"{_ANTI_WALLPAPER_TEMPLATE}\n---\n"
        f"{_FINAL_TEMPLATE_INSTRUCTION}\n---\n"
        f"{_NEGATIVE_TEMPLATE}"
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _prompt_section_template() -> str:
    return "\n".join(_PROMPT_SECTION_LABELS)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _append_section(prompt_lines: list[str], label: str, values: Any) -> None:
    normalized_values = _safe_list(values)
    if not normalized_values:
        return
    prompt_lines.append(f"{label}:")
    for value in normalized_values:
        prompt_lines.append(f"- {value}")


def _reference_manifest_lines(manifest: Mapping[str, Any]) -> list[str]:
    references = manifest.get("references")
    if not isinstance(references, list):
        return []
    lines: list[str] = []
    for reference in references:
        if not isinstance(reference, Mapping):
            continue
        reference_id = _safe_line(reference.get("reference_id"))
        course_id = _safe_line(reference.get("course_id"))
        visual_use = _safe_line(reference.get("visual_use"))
        group_position = _safe_line(reference.get("group_position"))
        media_asset_id = _safe_line(reference.get("media_asset_id"))
        if not reference_id or not course_id:
            continue
        parts = [reference_id, f"course_id={course_id}"]
        if group_position:
            parts.append(f"group_position={group_position}")
        if media_asset_id:
            parts.append(f"media_asset_id={media_asset_id}")
        if visual_use:
            parts.append(visual_use)
        lines.append("; ".join(parts))
    return lines


def _safe_list(values: Any) -> list[str]:
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        normalized = _safe_line(value)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def _safe_line(value: Any) -> str | None:
    normalized = " ".join(str(value or "").strip().split())
    return normalized or None


__all__ = [
    "PROMPT_TEMPLATE_VERSION",
    "SpecialOfferKeyArtPromptBundle",
    "build_special_offer_key_art_prompt",
    "hash_prompt_template",
]
