from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence
from uuid import UUID

from .special_offer_output_versioning import (
    LANDSCAPE_LUXURY_HYBRID_V1,
    SpecialOfferOutputSpec,
    output_matches_spec,
)
from .special_offer_readiness_projection_service import format_special_offer_price,education_offer_facts


RENDERED_FACTS_HASH_VERSION = "special_offer_composite_rendered_facts_v1"
HYBRID_LAYOUT_REVISION = "landscape_luxury_hybrid_layout_v1"
LOGO_ASSET_REVISION = "aveli_logo_clean_v1"
FONT_ASSET_REVISION = "noto_sans_bold_v1"
BRAND_ASSET_REVISION = "aveli_brand_palette_v1"
EDUCATION_OVERLAY_REVISION = 'education_commercial_overlay_v1'


def compute_composite_rendered_facts_hash(
    *,
    selected_key_art_generation_id: Any,
    selected_key_art_media_asset_id: Any,
    selected_key_art_content_hash: Any,
    ordered_course_sources: Sequence[Mapping[str, Any]],
    product_title: Any,
    product_tagline: Any,
    price_amount_cents: Any,
    price_currency: Any,
    compositor_version: Any,
    output_width: Any,
    output_height: Any,
    package_description: Any = None,
    generation_provider: Any = None,
    generation_model: Any = None,
    generation_input_hash: Any = None,
    stored_sellable: Any = None,
    lifecycle_status: Any = None,
    campaign_state: Any = None,
    terms_version: str | None = None,
    education_duration_months: int | None = None,
    included_membership_months: int | None = None,
    course_prices: Sequence[Mapping[str,Any]] = (),
) -> str:
    """Hash only pixels/text actually controlled by the hybrid compositor.

    The named unused arguments document and test facts deliberately excluded
    from the fingerprint.  They remain lineage/business facts, not pixels.
    """

    del (
        package_description,
        generation_provider,
        generation_model,
        generation_input_hash,
        stored_sellable,
        lifecycle_status,
        campaign_state,
    )
    normalized_currency = _required_text(price_currency).lower()
    amount = _required_positive_int(price_amount_cents)
    version = _required_text(compositor_version)
    width = _required_positive_int(output_width)
    height = _required_positive_int(output_height)
    payload = [
        RENDERED_FACTS_HASH_VERSION,
        version,
        _layout_revision(version),
        width,
        height,
        LOGO_ASSET_REVISION,
        FONT_ASSET_REVISION,
        BRAND_ASSET_REVISION,
        _required_uuid(selected_key_art_generation_id),
        _required_uuid(selected_key_art_media_asset_id),
        _required_hash(selected_key_art_content_hash),
        _required_text(product_title),
        _optional_text(product_tagline),
        amount,
        normalized_currency,
        format_special_offer_price(
            amount_cents=amount,
            price_currency=normalized_currency,
        ),
        [
            [
                _required_positive_int(source.get("position")),
                _required_uuid(source.get("course_id")),
                _required_uuid(source.get("media_asset_id")),
                _required_hash(source.get("media_content_hash")),
            ]
            for source in sorted(
                ordered_course_sources,
                key=lambda item: _required_positive_int(item.get("position")),
            )
        ],
    ]
    facts=education_offer_facts(dict(terms_version=terms_version,education_duration_months=education_duration_months,
        included_membership_months=included_membership_months))
    if facts:
        if sorted(str(c['course_id']) for c in course_prices)!=sorted(str(c['course_id']) for c in ordered_course_sources):
            raise ValueError('Rendered price comparison must cover exactly the rendered courses')
        separate,saving=_course_price_lineage(amount,normalized_currency,course_prices)
        payload.extend([terms_version,education_duration_months,included_membership_months,EDUCATION_OVERLAY_REVISION,
            separate,saving])
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(", ", ": "),
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def composite_output_is_current(
    output: Mapping[str, Any] | None,
    *,
    current_rendered_facts_hash: str | None,
    required_spec: SpecialOfferOutputSpec = LANDSCAPE_LUXURY_HYBRID_V1,
) -> bool:
    if output is None or not output_matches_spec(output, required_spec):
        return False
    stored_hash = _optional_hash(output.get("rendered_facts_hash"))
    stored_version = _optional_text(output.get("rendered_facts_hash_version"))
    current_hash = _optional_hash(current_rendered_facts_hash)
    return (
        stored_version == RENDERED_FACTS_HASH_VERSION
        and stored_hash is not None
        and current_hash is not None
        and stored_hash == current_hash
    )


async def compute_current_composite_rendered_facts_hash(
    conn: Any,
    *,
    special_offer_id: Any,
    output_spec: SpecialOfferOutputSpec = LANDSCAPE_LUXURY_HYBRID_V1,
) -> str:
    query = """
        select app.compute_special_offer_composite_rendered_facts_hash(
          %s::uuid,
          %s,
          %s,
          %s
        ) as rendered_facts_hash
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                _required_uuid(special_offer_id),
                output_spec.compositor_version,
                output_spec.output_width,
                output_spec.output_height,
            ),
        )
        row = await cur.fetchone()
    value = row[0] if row and not isinstance(row, Mapping) else (
        row.get("rendered_facts_hash") if row else None
    )
    return _required_hash(value)


def _course_price_lineage(
    amount: int, currency: str, course_prices: Sequence[Mapping[str, Any]]
) -> tuple[int | None, int | None]:
    if not course_prices or any(
        type(course.get("price_amount_cents")) is not int
        or course["price_amount_cents"] < 0
        or str(course.get("price_currency") or "").lower() != currency
        for course in course_prices
    ):
        return None, None
    separate = sum(course["price_amount_cents"] for course in course_prices)
    return separate, max(0, separate - amount)


def _layout_revision(compositor_version: str) -> str:
    if compositor_version == LANDSCAPE_LUXURY_HYBRID_V1.compositor_version:
        return HYBRID_LAYOUT_REVISION
    raise ValueError("unsupported compositor version")


def _required_text(value: Any) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("required text is missing")
    return normalized


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _required_positive_int(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("positive integer required")
    parsed = int(value)
    if parsed <= 0:
        raise ValueError("positive integer required")
    return parsed


def _required_uuid(value: Any) -> str:
    return str(UUID(_required_text(value)))


def _optional_hash(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    if len(normalized) != 64 or any(char not in "0123456789abcdef" for char in normalized):
        return None
    return normalized


def _required_hash(value: Any) -> str:
    normalized = _optional_hash(value)
    if normalized is None:
        raise ValueError("lowercase sha256 required")
    return normalized


__all__ = [
    "BRAND_ASSET_REVISION",
    "FONT_ASSET_REVISION",
    "HYBRID_LAYOUT_REVISION",
    "LOGO_ASSET_REVISION",
    "RENDERED_FACTS_HASH_VERSION",
    "composite_output_is_current",
    "compute_composite_rendered_facts_hash",
    "compute_current_composite_rendered_facts_hash",
]
