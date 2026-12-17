"""Explicit model validation preserves the existing projection boundary."""

from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import BaseModel, ValidationError

from app import schemas
from app.schemas.checkout import CheckoutCreateResponse
from app.services import special_offer_purchase_quote_service as purchase_quotes


COURSE_ID = "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"
MEDIA_ID = "BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB"
OFFER_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def _preview_payload() -> dict[str, object]:
    return {
        "course_id": COURSE_ID,
        "slug": "kurs",
        "title": "En kurs",
        "description": "Kursbeskrivning",
        "position": "1",
        "group_position": None,
        "lesson_count": "2",
        "exercise_count": 0,
        "cover_media_id": MEDIA_ID,
        "cover": {
            "media_id": MEDIA_ID,
            "state": "ready",
            "resolved_url": "https://media.example.test/cover.jpg",
        },
    }


def _image_payload() -> dict[str, object]:
    return {
        "media_id": MEDIA_ID,
        "state": "ready",
        "resolved_url": "https://media.example.test/offer.jpg",
        "compositor_version": None,
        "output_width": "160",
        "output_height": "90",
        "aspect_ratio": "1.7777777777777777",
    }


def _checkout_payload() -> dict[str, object]:
    quote = purchase_quotes.build_special_offer_purchase_quote(
        user_id=None,
        special_offer_id=OFFER_ID,
        package_amount_cents=13000,
        currency="sek",
        courses=[{"course_id": COURSE_ID, "course_title": "En kurs"}],
        included_membership_days=30,
    )
    return {
        "url": "https://checkout.example.test/session",
        "session_id": "session-test",
        "order_id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
        "price_quote": purchase_quotes.public_price_quote(quote),
    }


@pytest.mark.parametrize(
    "model,payload",
    [
        (schemas.SpecialOfferIncludedCoursePreview, _preview_payload()),
        (
            schemas.SpecialOfferIncludedCoursePreview,
            {**_preview_payload(), "cover": None, "cover_media_id": None},
        ),
        (schemas.SpecialOfferDiscoveryImage, _image_payload()),
        (
            schemas.SpecialOfferDiscoveryImage,
            {**_image_payload(), "aspect_ratio": None, "output_height": None},
        ),
        (CheckoutCreateResponse, _checkout_payload()),
        (CheckoutCreateResponse, {**_checkout_payload(), "price_quote": None}),
    ],
)
def test_explicit_validation_preserves_normalization(
    model: type[BaseModel], payload: dict[str, object]
):
    previous = model(**deepcopy(payload))
    explicit = model.model_validate(deepcopy(payload))
    assert explicit == previous
    assert explicit.model_dump(mode="json") == previous.model_dump(mode="json")


@pytest.mark.parametrize(
    "model,payload",
    [
        (schemas.SpecialOfferIncludedCoursePreview, {**_preview_payload(), "course_id": None}),
        (schemas.SpecialOfferIncludedCoursePreview, {**_preview_payload(), "course_id": "invalid"}),
        (schemas.SpecialOfferIncludedCoursePreview, {**_preview_payload(), "position": 0}),
        (
            schemas.SpecialOfferIncludedCoursePreview,
            {**_preview_payload(), "cover": {"media_id": MEDIA_ID, "state": "ready"}},
        ),
        (
            schemas.SpecialOfferIncludedCoursePreview,
            {
                **_preview_payload(),
                "cover": {"media_id": MEDIA_ID, "state": "ready", "resolved_url": " "},
            },
        ),
        (schemas.SpecialOfferIncludedCoursePreview, {**_preview_payload(), "unknown": True}),
        (schemas.SpecialOfferDiscoveryImage, {**_image_payload(), "media_id": None}),
        (schemas.SpecialOfferDiscoveryImage, {**_image_payload(), "media_id": "invalid"}),
        (schemas.SpecialOfferDiscoveryImage, {**_image_payload(), "resolved_url": ""}),
        (schemas.SpecialOfferDiscoveryImage, {**_image_payload(), "unknown": True}),
        (CheckoutCreateResponse, {**_checkout_payload(), "url": None}),
        (CheckoutCreateResponse, {**_checkout_payload(), "price_quote": {}}),
    ],
)
def test_explicit_validation_preserves_rejections(
    model: type[BaseModel], payload: dict[str, object]
):
    with pytest.raises(ValidationError) as previous:
        model(**deepcopy(payload))
    with pytest.raises(ValidationError) as explicit:
        model.model_validate(deepcopy(payload))
    assert explicit.value.errors(include_context=False, include_url=False) == (
        previous.value.errors(include_context=False, include_url=False)
    )
