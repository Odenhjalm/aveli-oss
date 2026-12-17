from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg import errors as psycopg_errors
from psycopg.rows import dict_row

from .special_offer_key_art_prompt_service import (
    PROMPT_TEMPLATE_VERSION,
    hash_prompt_template,
)
from .special_offer_source_resolution_service import resolve_special_offer_sources
from .special_offer_decided_family_direction import (
    DecidedFamilyDirection,
    resolve_decided_family_direction,
)
from .special_offers_service import SpecialOfferDomainError, get_offer

SOURCE_ART_PROFILE = "special_offer_campaign_composition_source_v1"
PERSISTED_SOURCE_ART_PROFILE = "special_offer_key_art_source_v1"
SOURCE_ART_INPUT_SCHEMA_VERSION = "special_offer_key_art_input_v3"
SEMANTIC_EXTRACTION_VERSION = "special_offer_semantic_extractor_v2"
SEMANTIC_MAPPING_VERSION = "special_offer_semantic_mapping_v1"
COURSE_COVER_REFERENCE_MANIFEST_VERSION = (
    "special_offer_course_cover_reference_manifest_v1"
)
VISUAL_REFERENCE_INPUT_VERSION = "special_offer_visual_reference_input_v1"

_PALETTE_CONSTRAINTS = (
    "Aveli turquoise",
    "soft cyan light",
    "soft lilac bloom",
    "warm premium luminosity",
)
_STYLE_CONSTRAINTS = (
    "luxury cinematic fantasy campaign artwork",
    "protagonist-led premium editorial key art",
    "source-art-driven coherent emotional world with symbolic story action",
    "standalone campaign artwork that carries most of the cinematic experience",
    "multi-course offer story without UI",
)
_EXCLUDED_CONTENT = (
    "readable text",
    "prices",
    "currency symbols",
    "Aveli logo",
    "brand marks",
    "UI elements",
    "checkout elements",
    "living artist imitation",
    "unsafe or off-brand imagery",
)
_PALETTE_DIRECTION = (
    "Aveli turquoise and cinematic cyan as refined luminous accents",
    "soft lilac bloom for mystery, depth, and sacred fantasy atmosphere",
    "warm premium gold key light and rim light only as atmosphere, never price",
    "dramatic but elegant contrast with controlled shadows and selective bloom",
)
_NEGATIVE_SPACE_INTENT = (
    (
        "reserve the left 52% as a softly lit warm ivory matte wall for backend title, logo and tagline; extend the"
        " calm lower-left surface to 60% width at 68-92% height for price overlays"
    ),
    (
        "keep people, faces, hands and detailed action beyond 60% of image width on the right; no props, foliage,"
        " candles, sparkles, hard edges or contrasting scenery behind the copy"
    ),
    "let the right side carry richer symbolic world detail while deterministic commerce finishing stays secondary",
)
_COMPOSITION_INTENT = (
    "one fresh luxury cinematic fantasy campaign world, not a collage and not a transformed course cover",
    "integrate governed course-cover image references as cinematic material inside one coherent world",
    "one emotionally dominant right-side protagonist with expressive posture and clear transformation energy",
    "layered foreground ritual objects, midground hero action, and background symbolic architecture or landscape"
    " concentrated on the right, outside the quiet left/lower copy area",
    "source art carries the campaign/world composition before deterministic backend commerce finishing",
    (
        "left/lower negative space, center hero preservation, and right-side visual richness for deterministic commerce"
        " finishing"
    ),
    "premium editorial key-art hierarchy with cinematic depth and narrative density on the right and a calm"
    " physical wall behind the backend text on the left",
)
_REFERENCE_VISUAL_USE = (
    "use as governed visual reference material for palette, motifs, scene props, "
    "ritual objects, protagonist cues, and symbolic world details; integrate into "
    "one campaign composition, never paste as a visible course card"
)
_EXCLUDED_MOTIFS = (
    "readable text",
    "numbers",
    "currency symbols",
    "logos",
    "brand marks",
    "UI panels",
    "checkout buttons",
    "watermarks",
    "medical cure imagery",
    "graphic violence",
    "living artist imitation",
    "generic stock-photo meditation scene",
    "decorative wallpaper",
    "empty mist background",
    "soft ambient gradient",
    "low-detail glow cloud",
    "washed-out pastel haze",
    "bland wellness poster",
    "UI-layered collage",
    "system-built dashboard look",
    "dominant course-cover panels",
)
_TEXT_LIMITS = {
    "product_title": 96,
    "product_description": 600,
    "product_tagline": 140,
    "course_title": 120,
    "course_description": 420,
    "family_name": 96,
    "lesson_title": 90,
    "summary": 220,
}
_MAX_LESSON_TITLE_SIGNALS = 4
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")
_BLOCKED_TEXT_PHRASES = (
    "guaranteed cure",
    "miracle cure",
    "medical cure",
    "cure disease",
    "cures disease",
    "diagnose",
    "treat cancer",
    "botar sjukdom",
    "garanterad lakning",
)

_SEMANTIC_MAPPINGS: tuple[dict[str, Any], ...] = (
    {
        "id": "intuition",
        "keywords": (
            "intuition",
            "intuitive",
            "intuitiv",
            "tarot",
            "tarotkort",
            "oracle",
            "orakel",
            "clairvoyance",
            "psychic",
            "inner knowing",
        ),
        "emotional_tone": "intuitive clarity and quiet mystery",
        "learning_outcome": "recognize subtle inner signals with more trust",
        "transformation_promise": "from uncertainty into intuitive clarity",
        "visual_motifs": (
            "moonlit cards",
            "constellation veil",
            "silver threshold",
            "candlelit intuition",
        ),
        "symbolic_archetypes": ("the intuitive seeker", "the oracle guide"),
        "atmosphere": "moonlit, mysterious, calm, and luminous",
    },
    {
        "id": "healing",
        "keywords": (
            "healing",
            "heal",
            "hela",
            "helande",
            "lakning",
            "restore",
            "restorative",
            "stress",
            "grief",
            "trauma",
            "balance",
        ),
        "emotional_tone": "restorative calm and gentle renewal",
        "learning_outcome": "build practices for steadier emotional presence",
        "transformation_promise": "from heaviness into grounded renewal",
        "visual_motifs": (
            "soft healing light",
            "glowing water",
            "renewal garden",
            "protective dawn haze",
        ),
        "symbolic_archetypes": ("the healer", "the protected pilgrim"),
        "atmosphere": "gentle, restorative, warm, and spacious",
    },
    {
        "id": "rebirth",
        "keywords": (
            "rebirth",
            "renewal",
            "transformation",
            "transform",
            "forvandling",
            "nystart",
            "shadow",
            "alchemy",
            "alchemical",
        ),
        "emotional_tone": "threshold courage and luminous change",
        "learning_outcome": "understand change as a guided inner passage",
        "transformation_promise": "from old patterns into a renewed self",
        "visual_motifs": (
            "alchemical threshold",
            "golden doorway",
            "rising dawn",
            "phoenix-like light without literal creatures",
        ),
        "symbolic_archetypes": ("the threshold walker", "the alchemist"),
        "atmosphere": "dramatic, radiant, and transformative",
    },
    {
        "id": "meditation",
        "keywords": (
            "meditation",
            "meditate",
            "mindful",
            "mindfulness",
            "breath",
            "andning",
            "stillness",
            "presence",
            "narvaro",
            "calm",
        ),
        "emotional_tone": "serene focus and embodied stillness",
        "learning_outcome": "cultivate calmer attention and inner steadiness",
        "transformation_promise": "from mental noise into spacious presence",
        "visual_motifs": (
            "floating light particles",
            "quiet water mirror",
            "breath-like luminous rings",
            "soft horizon glow",
        ),
        "symbolic_archetypes": ("the meditator", "the quiet witness"),
        "atmosphere": "still, spacious, breathable, and serene",
    },
    {
        "id": "guidance",
        "keywords": (
            "guidance",
            "guide",
            "vagledning",
            "clarity",
            "klarhet",
            "purpose",
            "path",
            "direction",
            "confidence",
            "insight",
        ),
        "emotional_tone": "guided clarity and confident orientation",
        "learning_outcome": "find a clearer path through layered choices",
        "transformation_promise": "from confusion into guided direction",
        "visual_motifs": (
            "luminous path",
            "distant guiding star",
            "clear glass prism",
            "open celestial map",
        ),
        "symbolic_archetypes": ("the guide", "the pathfinder"),
        "atmosphere": "clear, elevated, and quietly majestic",
    },
    {
        "id": "ritual",
        "keywords": (
            "ritual",
            "ceremony",
            "ceremoni",
            "sacred",
            "helig",
            "energy",
            "energi",
            "chakra",
            "vibration",
            "practice",
        ),
        "emotional_tone": "sacred focus and ceremonial depth",
        "learning_outcome": "shape repeated practice into meaningful ritual",
        "transformation_promise": "from scattered energy into intentional practice",
        "visual_motifs": (
            "sacred geometry",
            "ritual circle of light",
            "crystal glow",
            "ceremonial candle field",
        ),
        "symbolic_archetypes": ("the ritual keeper", "the sacred architect"),
        "atmosphere": "ceremonial, layered, and luminous",
    },
    {
        "id": "creative_expression",
        "keywords": (
            "creative",
            "creativity",
            "skapande",
            "expression",
            "uttryck",
            "voice",
            "writing",
            "story",
        ),
        "emotional_tone": "expressive confidence and inspired flow",
        "learning_outcome": "translate inner material into clear expression",
        "transformation_promise": "from hesitation into expressive confidence",
        "visual_motifs": (
            "luminous ink",
            "unfolding pages without readable text",
            "creative light stream",
            "open studio horizon",
        ),
        "symbolic_archetypes": ("the creator", "the storyteller"),
        "atmosphere": "inspired, elegant, and alive with motion",
    },
)


@dataclass(frozen=True, slots=True)
class SpecialOfferKeyArtInput:
    payload: dict[str, Any]
    source_art_input_hash: str


async def build_special_offer_key_art_input(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> SpecialOfferKeyArtInput:
    normalized_special_offer_id = _normalize_uuid(
        special_offer_id,
        code="special_offer_invalid_id",
    )
    offer = await get_offer(db, normalized_special_offer_id)
    resolved_sources = await resolve_special_offer_sources(
        db,
        normalized_special_offer_id,
    )
    course_rows = await _fetch_selected_course_rows(
        db,
        special_offer_id=normalized_special_offer_id,
    )
    course_rows_by_id = {
        _normalize_uuid(
            row["course_id"], code="special_offer_source_invalid_media"
        ): row
        for row in course_rows
    }
    decided_direction = resolve_decided_family_direction(
        offer_class=getattr(offer, "offer_class", None),
        course_group_ids=[row.get("course_group_id") for row in course_rows],
    )

    courses: list[dict[str, Any]] = []
    for source in resolved_sources:
        row = course_rows_by_id.get(str(source.course_id))
        if row is None:
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        courses.append(
            {
                "course_id": str(source.course_id),
                "selection_position": int(source.position),
                "group_position": int(source.group_position),
                "title": _normalize_required_text(
                    row.get("title"),
                    code="special_offer_source_invalid_media",
                    limit=_TEXT_LIMITS["course_title"],
                ),
                "family_name": _normalize_optional_text(
                    row.get("family_name"),
                    limit=_TEXT_LIMITS["family_name"],
                ),
                "description_excerpt": _normalize_optional_text(
                    row.get("course_description"),
                    limit=_TEXT_LIMITS["course_description"],
                    omit_if_blocked=True,
                ),
                "lesson_title_signals": _normalize_lesson_title_signals(
                    row.get("lesson_title_signals")
                ),
                "cover_media_asset_id": str(source.media_asset_id),
            }
        )

    reference_media_rows = await _fetch_course_cover_reference_rows(
        db,
        media_asset_ids=[str(source.media_asset_id) for source in resolved_sources],
    )
    course_cover_reference_manifest = _build_course_cover_reference_manifest(
        resolved_sources=resolved_sources,
        media_rows=reference_media_rows,
    )
    reference_items_by_course_id = {
        str(item["course_id"]): item
        for item in course_cover_reference_manifest["references"]
    }
    for course in courses:
        reference_item = reference_items_by_course_id.get(str(course["course_id"]))
        if reference_item is not None:
            course["course_cover_reference_id"] = str(reference_item["reference_id"])
            course["course_cover_reference_manifest_item_hash"] = str(
                reference_item["manifest_item_hash"]
            )

    product_title = _normalize_optional_text(
        getattr(offer, "product_title", None),
        limit=_TEXT_LIMITS["product_title"],
    )
    product_tagline = _normalize_optional_text(
        getattr(offer, "product_tagline", None),
        limit=_TEXT_LIMITS["product_tagline"],
        omit_if_blocked=True,
    )
    product_description = _normalize_optional_text(
        getattr(offer, "product_description", None),
        limit=_TEXT_LIMITS["product_description"],
        omit_if_blocked=True,
    )
    semantic_payload = extract_special_offer_key_art_semantics(
        product_title=product_title,
        product_description=product_description,
        product_tagline=product_tagline,
        selected_courses=courses,
        decided_direction=decided_direction,
    )

    payload = {
        "schema_version": SOURCE_ART_INPUT_SCHEMA_VERSION,
        "source_art_profile": SOURCE_ART_PROFILE,
        "source_art_persistence_profile": PERSISTED_SOURCE_ART_PROFILE,
        "special_offer_id": normalized_special_offer_id,
        "semantic_extraction": {
            "version": SEMANTIC_EXTRACTION_VERSION,
            "mapping_version": SEMANTIC_MAPPING_VERSION,
        },
        "prompt_template": {
            "version": PROMPT_TEMPLATE_VERSION,
            "hash": hash_prompt_template(),
        },
        "product_title": product_title,
        "product_tagline": product_tagline,
        "product_semantics": semantic_payload["product_semantics"],
        "selected_courses": semantic_payload["selected_courses"],
        "semantic_world": semantic_payload["semantic_world"],
        "course_cover_reference_manifest": course_cover_reference_manifest,
        "visual_constraints": {
            "palette": list(_PALETTE_CONSTRAINTS),
            "palette_direction": list(_PALETTE_DIRECTION),
            "style": list(_STYLE_CONSTRAINTS),
            "excluded_content": list(_EXCLUDED_CONTENT),
            "excluded_motifs": list(_EXCLUDED_MOTIFS),
            "negative_space_intent": list(_NEGATIVE_SPACE_INTENT),
        },
    }
    return SpecialOfferKeyArtInput(
        payload=payload,
        source_art_input_hash=hash_key_art_input_payload(payload),
    )


def hash_key_art_input_payload(payload: Mapping[str, Any]) -> str:
    encoded = canonical_key_art_input_json(payload).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonical_key_art_input_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def bind_prompt_template_to_key_art_input(
    key_art_input: SpecialOfferKeyArtInput,
    *,
    prompt_template_version: str,
    prompt_template_hash: str,
) -> SpecialOfferKeyArtInput:
    payload = dict(key_art_input.payload)
    payload["prompt_template"] = {
        "version": _normalize_required_text(
            prompt_template_version,
            code="special_offer_key_art_prompt_invalid",
            limit=96,
        ),
        "hash": _normalize_required_text(
            prompt_template_hash,
            code="special_offer_key_art_prompt_invalid",
            limit=128,
        ),
    }
    return SpecialOfferKeyArtInput(
        payload=payload,
        source_art_input_hash=hash_key_art_input_payload(payload),
    )


def course_cover_reference_items(
    key_art_input: SpecialOfferKeyArtInput,
) -> list[dict[str, Any]]:
    manifest = key_art_input.payload.get("course_cover_reference_manifest")
    if not isinstance(manifest, Mapping):
        return []
    references = manifest.get("references")
    if not isinstance(references, list):
        return []
    return [
        dict(reference) for reference in references if isinstance(reference, Mapping)
    ]


def extract_special_offer_key_art_semantics(
    *,
    product_title: str | None,
    product_description: str | None,
    product_tagline: str | None,
    selected_courses: list[Mapping[str, Any]],
    decided_direction: DecidedFamilyDirection | None = None,
) -> dict[str, Any]:
    product_title = _normalize_optional_text(
        product_title,
        limit=_TEXT_LIMITS["product_title"],
    )
    product_description = _normalize_optional_text(
        product_description,
        limit=_TEXT_LIMITS["product_description"],
        omit_if_blocked=True,
    )
    product_tagline = _normalize_optional_text(
        product_tagline,
        limit=_TEXT_LIMITS["product_tagline"],
        omit_if_blocked=True,
    )
    product_semantics = {
        "title": product_title,
        "tagline": product_tagline,
        "description_excerpt": product_description,
        "offer_theme_summary": _summarize_offer_theme(
            product_title=product_title,
            product_description=product_description,
            product_tagline=product_tagline,
        ),
    }

    corpus_parts = [product_title, product_description, product_tagline]
    normalized_courses: list[dict[str, Any]] = []
    for course in selected_courses:
        title = _normalize_required_text(
            course.get("title"),
            code="special_offer_source_invalid_media",
            limit=_TEXT_LIMITS["course_title"],
        )
        description = _normalize_optional_text(
            course.get("description_excerpt") or course.get("course_description"),
            limit=_TEXT_LIMITS["course_description"],
            omit_if_blocked=True,
        )
        family_name = _normalize_optional_text(
            course.get("family_name"),
            limit=_TEXT_LIMITS["family_name"],
        )
        lesson_titles = _normalize_lesson_title_signals(
            course.get("lesson_title_signals")
        )
        course_text = " ".join(
            value
            for value in [title, description, family_name, " ".join(lesson_titles)]
            if value
        )
        course_mapping_ids = _mapping_ids_for_text(course_text)
        normalized_course = {
            "course_id": str(course.get("course_id") or "").strip(),
            "selection_position": int(course.get("selection_position") or 0),
            "group_position": int(course.get("group_position") or 0),
            "title": title,
            "family_name": family_name,
            "description_excerpt": description,
            "lesson_title_signals": lesson_titles,
            "theme_summary": _summarize_course_theme(
                title=title,
                description=description,
                family_name=family_name,
                lesson_titles=lesson_titles,
            ),
            "semantic_signals": course_mapping_ids,
            "cover_media_asset_id": str(
                course.get("cover_media_asset_id") or ""
            ).strip(),
            "course_cover_reference_id": str(
                course.get("course_cover_reference_id") or ""
            ).strip(),
            "course_cover_reference_manifest_item_hash": str(
                course.get("course_cover_reference_manifest_item_hash") or ""
            ).strip(),
        }
        normalized_courses.append(normalized_course)
        corpus_parts.extend([title, description, family_name, " ".join(lesson_titles)])

    matched_mappings = _matched_mappings(
        " ".join(value for value in corpus_parts if value)
    )
    semantic_world = _build_semantic_world(
        matched_mappings=matched_mappings,
        product_semantics=product_semantics,
        selected_courses=normalized_courses,
        decided_direction=decided_direction,
    )
    return {
        "product_semantics": product_semantics,
        "selected_courses": normalized_courses,
        "semantic_world": semantic_world,
    }


async def _fetch_selected_course_rows(
    db: Any,
    *,
    special_offer_id: str,
) -> list[dict[str, Any]]:
    query = """
        select
            soc.course_id,
            soc.position,
            c.title,
            c.group_position,
            c.course_group_id::text as course_group_id,
            cf.name as family_name,
            cpc.description as course_description,
            coalesce(
                jsonb_agg(
                    jsonb_build_object(
                        'lesson_title', l.lesson_title,
                        'position', l.position
                    )
                    order by l.position asc, l.id asc
                ) filter (where l.id is not null),
                '[]'::jsonb
            ) as lesson_title_signals
        from app.special_offer_courses as soc
        join app.courses as c
          on c.id = soc.course_id
        left join app.course_families as cf
          on cf.id = c.course_group_id
        left join app.course_public_content as cpc
          on cpc.course_id = c.id
        left join app.lessons as l
          on l.course_id = c.id
        where soc.special_offer_id = %s::uuid
        group by
            soc.course_id,
            soc.position,
            c.title,
            c.group_position,
            c.course_group_id,
            cf.name,
            cpc.description
        order by soc.position asc, soc.course_id asc
    """
    try:
        async with _connection_scope(db) as conn:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (special_offer_id,))
                rows = await cur.fetchall()
    except PsycopgError as exc:
        raise _map_database_error(exc) from exc
    return [dict(row) for row in (rows or [])]


async def _fetch_course_cover_reference_rows(
    db: Any,
    *,
    media_asset_ids: list[str],
) -> list[dict[str, Any]]:
    unique_media_asset_ids = list(
        dict.fromkeys(str(value) for value in media_asset_ids)
    )
    query = """
        select
            ma.id,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.state::text as state,
            ma.playback_format,
            ma.file_size,
            ma.content_hash,
            ma.content_hash_algorithm
        from app.media_assets as ma
        where ma.id = any(%s::uuid[])
    """
    try:
        async with _connection_scope(db) as conn:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (unique_media_asset_ids,))
                rows = await cur.fetchall()
    except PsycopgError as exc:
        raise _map_database_error(exc) from exc

    normalized_rows = [dict(row) for row in (rows or [])]
    if len(normalized_rows) != len(unique_media_asset_ids):
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )
    return normalized_rows


def _build_course_cover_reference_manifest(
    *,
    resolved_sources: list[Any],
    media_rows: list[Mapping[str, Any]],
) -> dict[str, Any]:
    media_rows_by_id = {
        _normalize_uuid(row.get("id"), code="special_offer_source_invalid_media"): row
        for row in media_rows
    }
    ordered_sources = sorted(
        resolved_sources,
        key=lambda source: (
            -int(source.group_position),
            int(source.position),
            str(source.course_id),
        ),
    )

    references: list[dict[str, Any]] = []
    for index, source in enumerate(ordered_sources, start=1):
        media_asset_id = _normalize_uuid(
            source.media_asset_id,
            code="special_offer_source_invalid_media",
        )
        media_row = media_rows_by_id.get(media_asset_id)
        if media_row is None:
            raise SpecialOfferDomainError(
                "special_offer_source_invalid_media",
                status_code=400,
            )
        _validate_course_cover_reference_media_row(media_row)
        item = {
            "reference_id": f"course_cover_ref_{index:02d}",
            "reference_role": "course_cover_visual_reference",
            "visual_use": _REFERENCE_VISUAL_USE,
            "course_id": str(source.course_id),
            "selection_position": int(source.position),
            "group_position": int(source.group_position),
            "media_asset_id": media_asset_id,
            "content_hash": _normalize_required_text(
                media_row.get("content_hash"),
                code="special_offer_source_invalid_media",
                limit=128,
            ),
            "content_hash_algorithm": _normalize_required_text(
                media_row.get("content_hash_algorithm") or "sha256",
                code="special_offer_source_invalid_media",
                limit=32,
            ).lower(),
            "playback_format": _normalize_optional_text(
                media_row.get("playback_format"),
                limit=16,
            ),
        }
        references.append(
            {
                **item,
                "manifest_item_hash": hash_key_art_input_payload(item),
            }
        )

    return {
        "version": COURSE_COVER_REFERENCE_MANIFEST_VERSION,
        "visual_reference_input_version": VISUAL_REFERENCE_INPUT_VERSION,
        "ordering": "group_position_desc_selection_position_course_id",
        "reference_count": len(references),
        "references": references,
    }


def _validate_course_cover_reference_media_row(row: Mapping[str, Any]) -> None:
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
            "special_offer_source_not_ready",
            status_code=400,
        )
    content_hash = _normalize_optional_text(row.get("content_hash"), limit=128)
    if not content_hash:
        raise SpecialOfferDomainError(
            "special_offer_source_invalid_media",
            status_code=400,
        )


@asynccontextmanager
async def _connection_scope(db: Any):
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


def _normalize_uuid(value: UUID | str, *, code: str) -> str:
    try:
        return str(UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SpecialOfferDomainError(code, status_code=400) from exc


def _normalize_optional_text(
    value: Any,
    *,
    limit: int | None = None,
    omit_if_blocked: bool = False,
) -> str | None:
    normalized = _CONTROL_CHAR_RE.sub(" ", str(value or ""))
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    if omit_if_blocked and _contains_blocked_text(normalized):
        return None
    if limit is not None and len(normalized) > limit:
        normalized = normalized[:limit].rstrip()
    return normalized or None


def _normalize_required_text(
    value: Any,
    *,
    code: str,
    limit: int | None = None,
) -> str:
    normalized = _normalize_optional_text(value, limit=limit)
    if normalized is None:
        raise SpecialOfferDomainError(code, status_code=400)
    return normalized


def _normalize_lesson_title_signals(value: Any) -> list[str]:
    raw_items: Any = value
    if isinstance(value, str):
        try:
            raw_items = json.loads(value)
        except ValueError:
            raw_items = []
    if not isinstance(raw_items, list):
        return []
    titles: list[str] = []
    for item in raw_items:
        raw_title = item.get("lesson_title") if isinstance(item, Mapping) else item
        title = _normalize_optional_text(raw_title, limit=_TEXT_LIMITS["lesson_title"])
        if title and title not in titles:
            titles.append(title)
        if len(titles) >= _MAX_LESSON_TITLE_SIGNALS:
            break
    return titles


def _contains_blocked_text(value: str) -> bool:
    normalized = _normalize_for_matching(value)
    return any(phrase in normalized for phrase in _BLOCKED_TEXT_PHRASES)


def _normalize_for_matching(value: Any) -> str:
    ascii_text = (
        unicodedata.normalize("NFKD", str(value or ""))
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    return _WHITESPACE_RE.sub(" ", ascii_text.lower()).strip()


def _mapping_ids_for_text(text: str) -> list[str]:
    return [mapping["id"] for mapping in _matched_mappings(text)]


def _matched_mappings(text: str) -> list[dict[str, Any]]:
    normalized_text = _normalize_for_matching(text)
    matched: list[dict[str, Any]] = []
    for mapping in _SEMANTIC_MAPPINGS:
        keywords = mapping.get("keywords", ())
        if any(str(keyword) in normalized_text for keyword in keywords):
            matched.append(mapping)
    return matched


def _summarize_offer_theme(
    *,
    product_title: str | None,
    product_description: str | None,
    product_tagline: str | None,
) -> str:
    if product_description:
        base = _first_sentence(product_description)
    elif product_tagline:
        base = product_tagline
    elif product_title:
        base = product_title
    else:
        base = "A premium Aveli learning offer"
    if product_title and product_title not in base:
        base = f"{product_title}: {base}"
    return _cap_text(base, _TEXT_LIMITS["summary"]) or "A premium Aveli learning offer"


def _summarize_course_theme(
    *,
    title: str,
    description: str | None,
    family_name: str | None,
    lesson_titles: list[str],
) -> str:
    if description:
        base = _first_sentence(description)
    elif lesson_titles:
        base = "Lessons: " + "; ".join(lesson_titles[:_MAX_LESSON_TITLE_SIGNALS])
    elif family_name:
        base = f"Part of {family_name}"
    else:
        base = "Selected course theme"
    return _cap_text(f"{title}: {base}", _TEXT_LIMITS["summary"]) or title


def _build_semantic_world(
    *,
    matched_mappings: list[dict[str, Any]],
    product_semantics: Mapping[str, Any],
    selected_courses: list[Mapping[str, Any]],
    decided_direction: DecidedFamilyDirection | None = None,
) -> dict[str, Any]:
    mapping_ids = [str(mapping["id"]) for mapping in matched_mappings]
    emotional_tones = _unique_values(
        str(mapping["emotional_tone"]) for mapping in matched_mappings
    )
    learning_outcomes = _unique_values(
        str(mapping["learning_outcome"]) for mapping in matched_mappings
    )
    transformations = _unique_values(
        str(mapping["transformation_promise"]) for mapping in matched_mappings
    )
    visual_motifs = _unique_values(
        motif
        for mapping in matched_mappings
        for motif in mapping.get("visual_motifs", ())
    )
    symbolic_archetypes = _unique_values(
        archetype
        for mapping in matched_mappings
        for archetype in mapping.get("symbolic_archetypes", ())
    )
    atmosphere_cues = _unique_values(
        str(mapping["atmosphere"]) for mapping in matched_mappings
    )

    excluded_motifs = list(_EXCLUDED_MOTIFS)
    if decided_direction is not None:
        art = decided_direction.art_direction
        emotional_tones = _unique_values([art.emotional_tone, *emotional_tones])
        learning_outcomes = _unique_values([art.learning_outcome, *learning_outcomes])
        transformations = _unique_values([art.transformation_promise, *transformations])
        visual_motifs = _unique_values([*art.visual_motifs, *visual_motifs])
        symbolic_archetypes = _unique_values(
            [*art.symbolic_archetypes, *symbolic_archetypes]
        )
        atmosphere_cues = _unique_values([art.atmosphere, *atmosphere_cues])
        excluded_motifs = _unique_values([*excluded_motifs, *art.excluded_motifs])

    if not emotional_tones:
        emotional_tones = ["premium calm, guided curiosity, and luminous focus"]
    if not learning_outcomes:
        learning_outcomes = [
            "explore the selected course themes through a coherent learning journey"
        ]
    if not transformations:
        transformations = [
            "from scattered curiosity into a more focused sense of direction"
        ]
    if not visual_motifs:
        visual_motifs = [
            "luminous threshold",
            "soft celestial depth",
            "premium atmospheric light",
        ]
    if not symbolic_archetypes:
        symbolic_archetypes = ["the learner crossing a luminous threshold"]
    if not atmosphere_cues:
        atmosphere_cues = ["cinematic, premium, spacious, and emotionally warm"]

    course_summaries = [
        str(course.get("theme_summary") or "").strip()
        for course in selected_courses
        if str(course.get("theme_summary") or "").strip()
    ]
    hero_archetype = symbolic_archetypes[0]
    hero_motifs = ", ".join(visual_motifs[:3])
    hero_scene_direction = _cap_text(
        (
            f"Depict one emotionally dominant human protagonist as "
            f"{hero_archetype} inside a luxury cinematic fantasy campaign "
            f"world, surrounded by {hero_motifs}. Use expressive posture, "
            "symbolic story action, and visible transformation energy from "
            "the transformation themes. The hero and surrounding world must "
            "carry the emotional/cinematic experience before commerce "
            "overlays are added."
        ),
        360,
    )
    if decided_direction is not None:
        hero_scene_direction = _cap_text(decided_direction.art_direction.brief, 360)
    return {
        "matched_theme_ids": mapping_ids,
        **(
            {"decided_direction": decided_direction.payload()}
            if decided_direction is not None
            else {}
        ),
        "offer_theme_summary": str(
            product_semantics.get("offer_theme_summary")
            or "A premium Aveli learning offer"
        ),
        "course_theme_summaries": course_summaries,
        "learning_outcomes": learning_outcomes[:5],
        "transformation_promises": transformations[:5],
        "emotional_tone": ", ".join(emotional_tones[:4]),
        "visual_motifs": visual_motifs[:8],
        "symbolic_archetypes": symbolic_archetypes[:6],
        "hero_scene_direction": hero_scene_direction,
        "atmosphere_direction": _cap_text(
            (
                "; ".join(atmosphere_cues[:4])
                + "; cinematic depth, premium material detail, warm gold key "
                "light, cyan-lilac accents, controlled contrast, and narrative "
                "atmosphere with purpose"
            ),
            280,
        ),
        "composition_intent": list(_COMPOSITION_INTENT),
        "negative_space_intent": list(_NEGATIVE_SPACE_INTENT),
        "palette_direction": list(_PALETTE_DIRECTION),
        "excluded_motifs": excluded_motifs,
        "safety_constraints": [
            "no medical, spiritual, or financial guarantees",
            "no living artist or protected style imitation",
            "no readable text, numbers, price, logo, UI, or checkout imagery",
        ],
    }


def _first_sentence(value: str) -> str:
    normalized = _normalize_optional_text(value) or ""
    for marker in (". ", "! ", "? ", "\n"):
        if marker in normalized:
            return normalized.split(marker, 1)[0].strip()
    return normalized


def _cap_text(value: str, limit: int) -> str:
    normalized = _normalize_optional_text(value, limit=limit)
    return normalized or ""


def _unique_values(values: Any) -> list[str]:
    result: list[str] = []
    for value in values:
        normalized = _normalize_optional_text(value, limit=160)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def _map_database_error(exc: PsycopgError) -> SpecialOfferDomainError:
    if isinstance(exc, (psycopg_errors.UndefinedTable, psycopg_errors.UndefinedColumn)):
        return SpecialOfferDomainError(
            "special_offer_domain_unavailable",
            status_code=503,
        )
    return SpecialOfferDomainError(
        "special_offer_domain_unavailable",
        status_code=503,
    )


__all__ = [
    "COURSE_COVER_REFERENCE_MANIFEST_VERSION",
    "PERSISTED_SOURCE_ART_PROFILE",
    "SEMANTIC_EXTRACTION_VERSION",
    "SEMANTIC_MAPPING_VERSION",
    "SOURCE_ART_INPUT_SCHEMA_VERSION",
    "SOURCE_ART_PROFILE",
    "VISUAL_REFERENCE_INPUT_VERSION",
    "SpecialOfferKeyArtInput",
    "bind_prompt_template_to_key_art_input",
    "build_special_offer_key_art_input",
    "canonical_key_art_input_json",
    "course_cover_reference_items",
    "extract_special_offer_key_art_semantics",
    "hash_key_art_input_payload",
]
