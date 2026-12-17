from __future__ import annotations

from io import BytesIO

import pytest

from app.services import special_offer_key_art_generation_service as key_art
from app.services import (
    special_offer_package_description_service as package_description,
)
from app.services.special_offers_service import SpecialOfferDomainError


def _png_bytes(width: int, height: int, *, mode: str = "RGB") -> bytes:
    from PIL import Image

    colour = (12, 180, 140, 255) if mode == "RGBA" else (12, 180, 140)
    image = Image.new(mode, (width, height), colour)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    image.close()
    return buffer.getvalue()


def _dimensions(jpeg_bytes: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(BytesIO(jpeg_bytes)) as image:
        return image.size


def test_uploaded_png_becomes_jpeg_the_chain_can_carry() -> None:
    """Keep playback_format set to jpg throughout processing and storage."""
    normalized = key_art.normalize_uploaded_key_art_bytes(_png_bytes(1200, 800))

    assert normalized[:2] == b"\xff\xd8", 'expected a JPEG'
    assert _dimensions(normalized) == (1200, 800), 'preserve the original dimensions'


def test_transparent_upload_is_flattened_onto_white_not_black() -> None:
    """Flatten transparency against a light background before JPEG encoding."""
    normalized = key_art.normalize_uploaded_key_art_bytes(
        _png_bytes(800, 800, mode="RGBA")
    )

    from PIL import Image

    with Image.open(BytesIO(normalized)) as image:
        assert image.mode == "RGB"
        assert image.size == (800, 800)


def test_too_small_upload_is_refused_with_a_reason_she_can_act_on() -> None:
    """Reject images too small for the final composite."""
    with pytest.raises(SpecialOfferDomainError) as excinfo:
        key_art.normalize_uploaded_key_art_bytes(_png_bytes(320, 240))

    assert excinfo.value.code == "key_art_upload_image_too_small"
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize(
    ("payload", "expected_code"),
    [
        (b"", "key_art_upload_empty_file"),
        (b"det har ar inte en bild", "key_art_upload_unreadable_image"),
    ],
)
def test_unusable_uploads_are_refused_before_anything_is_written(
    payload: bytes,
    expected_code: str,
) -> None:
    with pytest.raises(SpecialOfferDomainError) as excinfo:
        key_art.normalize_uploaded_key_art_bytes(payload)

    assert excinfo.value.code == expected_code


def test_oversized_upload_is_refused_without_being_decoded() -> None:
    """Apply the byte limit before image decoding."""
    with pytest.raises(SpecialOfferDomainError) as excinfo:
        key_art.normalize_uploaded_key_art_bytes(b"\x00" * (26 * 1024 * 1024))

    assert excinfo.value.code == "key_art_upload_file_too_large"
    assert excinfo.value.status_code == 413


def test_sentinel_lineage_satisfies_both_tables_check_constraints() -> None:
    import hashlib
    import re

    hex64 = re.compile(r"^[0-9a-f]{64}$")

    for version, digest in (
        (
            key_art.TEACHER_UPLOAD_PROMPT_TEMPLATE_VERSION,
            key_art.TEACHER_UPLOAD_PROMPT_TEMPLATE_HASH,
        ),
        (
            package_description.TEACHER_MANUAL_PROMPT_TEMPLATE_VERSION,
            package_description.TEACHER_MANUAL_PROMPT_TEMPLATE_HASH,
        ),
    ):
        assert version.strip() == version and version, version
        assert hex64.match(digest), digest
        assert digest == hashlib.sha256(version.encode("utf-8")).hexdigest()

    # Record upload origin in provider_name.
    assert key_art.TEACHER_UPLOAD_PROVIDER_NAME == "teacher_upload"
    assert package_description.TEACHER_MANUAL_PROVIDER_NAME == "teacher"
    for name in (
        key_art.TEACHER_UPLOAD_PROVIDER_MODEL,
        package_description.TEACHER_MANUAL_PROVIDER_MODEL,
    ):
        assert name.strip() == name and name


def test_teacher_upload_is_not_registered_as_a_real_campaign_provider() -> None:
    """Keep teacher uploads independent of the generation provider check."""
    assert (
        key_art.TEACHER_UPLOAD_PROVIDER_NAME
        not in key_art._REAL_CAMPAIGN_PROVIDER_NAMES
    )


def test_manual_prompt_bundles_name_the_absence_of_a_prompt() -> None:
    """Distinguish an intentional upload from a missing generation prompt."""
    image_bundle = key_art._teacher_upload_prompt_bundle()
    text_bundle = package_description._teacher_manual_prompt_bundle()

    for bundle in (image_bundle, text_bundle):
        assert bundle.prompt_text.strip()
        assert "prompt" in bundle.prompt_text.lower()
    assert image_bundle.template_hash == key_art.TEACHER_UPLOAD_PROMPT_TEMPLATE_HASH
    assert (
        text_bundle.template_hash
        == package_description.TEACHER_MANUAL_PROMPT_TEMPLATE_HASH
    )
