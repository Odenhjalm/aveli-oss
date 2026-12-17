from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class SpecialOfferOutputSpec:
    compositor_version: str
    output_width: int
    output_height: int

    @property
    def aspect_ratio(self) -> float:
        return derive_aspect_ratio(
            self.output_width,
            self.output_height,
        )


LEGACY_SQUARE_V1 = SpecialOfferOutputSpec(
    compositor_version="legacy_square_v1",
    output_width=1600,
    output_height=1600,
)

LANDSCAPE_LUXURY_V1 = SpecialOfferOutputSpec(
    compositor_version="landscape_luxury_v1",
    output_width=1600,
    output_height=1000,
)

LANDSCAPE_LUXURY_HYBRID_V1 = SpecialOfferOutputSpec(
    compositor_version="landscape_luxury_hybrid_v1",
    output_width=1600,
    output_height=1000,
)

CANONICAL_SPECIAL_OFFER_OUTPUT_SPEC = LANDSCAPE_LUXURY_HYBRID_V1

CURRENT_COMPOSITOR_OUTPUT_SPEC = CANONICAL_SPECIAL_OFFER_OUTPUT_SPEC
RUNTIME_REQUIRED_OUTPUT_SPEC = CURRENT_COMPOSITOR_OUTPUT_SPEC
CAMPAIGN_REQUIRED_OUTPUT_SPEC = LANDSCAPE_LUXURY_HYBRID_V1

IMAGE_VERSION_STALE = "image_version_stale"
IMAGE_REQUIRED = "image_required"


def derive_aspect_ratio(output_width: Any, output_height: Any) -> float:
    width = int(output_width)
    height = int(output_height)
    if width <= 0 or height <= 0:
        raise ValueError("output dimensions must be positive")
    return round(width / height, 6)


def maybe_derive_aspect_ratio(output_width: Any, output_height: Any) -> float | None:
    try:
        return derive_aspect_ratio(output_width, output_height)
    except (TypeError, ValueError):
        return None


def spec_metadata(spec: SpecialOfferOutputSpec) -> dict[str, Any]:
    return {
        "compositor_version": spec.compositor_version,
        "output_width": spec.output_width,
        "output_height": spec.output_height,
        "aspect_ratio": spec.aspect_ratio,
    }


def output_metadata_from_mapping(
    row: Mapping[str, Any] | None,
    *,
    version_key: str = "compositor_version",
    width_key: str = "output_width",
    height_key: str = "output_height",
    aspect_key: str = "aspect_ratio",
) -> dict[str, Any]:
    if row is None:
        return {
            "compositor_version": None,
            "output_width": None,
            "output_height": None,
            "aspect_ratio": None,
        }

    version = _normalize_optional_text(row.get(version_key))
    width = _normalize_optional_int(row.get(width_key))
    height = _normalize_optional_int(row.get(height_key))
    aspect = _normalize_optional_float(row.get(aspect_key))
    if aspect is None and width is not None and height is not None:
        aspect = maybe_derive_aspect_ratio(width, height)

    return {
        "compositor_version": version,
        "output_width": width,
        "output_height": height,
        "aspect_ratio": aspect,
    }


def output_matches_spec(
    row: Mapping[str, Any] | None,
    spec: SpecialOfferOutputSpec,
    *,
    version_key: str = "compositor_version",
    width_key: str = "output_width",
    height_key: str = "output_height",
) -> bool:
    metadata = output_metadata_from_mapping(
        row,
        version_key=version_key,
        width_key=width_key,
        height_key=height_key,
    )
    return (
        metadata["compositor_version"] == spec.compositor_version
        and metadata["output_width"] == spec.output_width
        and metadata["output_height"] == spec.output_height
    )


def output_matches_runtime_currentness(
    row: Mapping[str, Any] | None,
    *,
    required_spec: SpecialOfferOutputSpec = RUNTIME_REQUIRED_OUTPUT_SPEC,
) -> bool:
    if row is None:
        return False

    normalized_row = {
        "compositor_version": _first_present(
            row,
            "compositor_version",
            "active_compositor_version",
        ),
        "output_width": _first_present(row, "output_width", "active_output_width"),
        "output_height": _first_present(row, "output_height", "active_output_height"),
    }
    if not output_matches_spec(normalized_row, required_spec):
        return False
    if required_spec != LANDSCAPE_LUXURY_HYBRID_V1:
        return False

    output_source_art_generation_id = _normalize_optional_text(
        _first_present(
            row,
            "source_art_generation_id",
            "active_output_source_art_generation_id",
        )
    )
    active_source_art_generation_id = _normalize_optional_text(
        _first_present(row, "active_source_art_generation_id")
    )
    return (
        output_source_art_generation_id is not None
        and output_source_art_generation_id == active_source_art_generation_id
    )


def output_matches_campaign_success(
    row: Mapping[str, Any] | None,
    *,
    required_spec: SpecialOfferOutputSpec = CAMPAIGN_REQUIRED_OUTPUT_SPEC,
) -> bool:
    if not output_matches_spec(row, required_spec):
        return False
    source_art_generation_id = _normalize_optional_text(
        _first_present(
            row or {},
            "source_art_generation_id",
            "active_output_source_art_generation_id",
        )
    )
    return source_art_generation_id is not None


def image_stale_reason_for_output(
    row: Mapping[str, Any] | None,
    *,
    base_image_current: bool,
    required_spec: SpecialOfferOutputSpec = RUNTIME_REQUIRED_OUTPUT_SPEC,
    version_key: str = "compositor_version",
    width_key: str = "output_width",
    height_key: str = "output_height",
) -> str:
    if row is not None and base_image_current:
        normalized_row = dict(row)
        if version_key != "compositor_version" and version_key in row:
            normalized_row["compositor_version"] = row.get(version_key)
        if width_key != "output_width" and width_key in row:
            normalized_row["output_width"] = row.get(width_key)
        if height_key != "output_height" and height_key in row:
            normalized_row["output_height"] = row.get(height_key)
        if not output_matches_runtime_currentness(
            normalized_row,
            required_spec=required_spec,
        ):
            return IMAGE_VERSION_STALE
    return IMAGE_REQUIRED


def _normalize_optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _normalize_optional_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_optional_float(value: Any) -> float | None:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return None


def _first_present(row: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row:
            return row.get(key)
    return None


__all__ = [
    "CANONICAL_SPECIAL_OFFER_OUTPUT_SPEC",
    "CAMPAIGN_REQUIRED_OUTPUT_SPEC",
    "CURRENT_COMPOSITOR_OUTPUT_SPEC",
    "IMAGE_REQUIRED",
    "IMAGE_VERSION_STALE",
    "LANDSCAPE_LUXURY_V1",
    "LANDSCAPE_LUXURY_HYBRID_V1",
    "LEGACY_SQUARE_V1",
    "RUNTIME_REQUIRED_OUTPUT_SPEC",
    "SpecialOfferOutputSpec",
    "derive_aspect_ratio",
    "image_stale_reason_for_output",
    "maybe_derive_aspect_ratio",
    "output_matches_campaign_success",
    "output_matches_runtime_currentness",
    "output_matches_spec",
    "output_metadata_from_mapping",
    "spec_metadata",
]
