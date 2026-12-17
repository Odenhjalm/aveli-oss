from __future__ import annotations

from typing import Any, Mapping

def education_offer_facts(value: Mapping[str,Any]) -> dict[str,Any]:
    version=value.get('terms_version')
    if version is None:
        if value.get('education_duration_months') is not None or value.get('included_membership_months') is not None:
            raise ValueError('membership_terms_invalid')
        return {}
    months=value.get('education_duration_months')
    if version!='education_package_v3' or type(months) is not int or months not in (9,12) or value.get('included_membership_months')!=months:
        raise ValueError('membership_terms_invalid')
    return {
        'terms_version':version,'education_duration_months':months,'included_membership_months':months,
        'education_membership_text': ('Ettårig utbildning. Medlemskap i Aveli ingår under hela utbildningsåret.' if months==12
                                    else 'Utbildning i 9 månader. Medlemskap i Aveli ingår under hela utbildningen.'),
        'existing_member_text':f'{months} månader läggs till efter din befintliga medlemstid. Ditt abonnemang fortsätter därefter om det inte är uppsagt.',
        'new_member_text':'Engångsköp. Inget löpande abonnemang startas.',
    }

from .special_offer_output_versioning import (
    IMAGE_REQUIRED,
    RUNTIME_REQUIRED_OUTPUT_SPEC,
    SpecialOfferOutputSpec,
    image_stale_reason_for_output,
    output_matches_runtime_currentness,
    output_metadata_from_mapping,
)


def format_special_offer_price(
    *,
    amount_cents: int,
    price_currency: str,
) -> str:
    currency = str(price_currency or "").strip().lower()
    whole_units, fractional_units = divmod(int(amount_cents), 100)
    if currency == "sek":
        if fractional_units == 0:
            return f"{whole_units} kr"
        return f"{whole_units},{fractional_units:02d} kr"
    return f"{whole_units}.{fractional_units:02d} {currency.upper()}"


def build_readiness_projection(readiness, *, price_amount_cents, price_currency,
                               state_hash, required_output_spec=RUNTIME_REQUIRED_OUTPUT_SPEC):
    from .education_package_catalog_policy import restrict_package_projection
    projection = _build_readiness_projection(readiness, price_amount_cents=price_amount_cents,
        price_currency=price_currency, state_hash=state_hash, required_output_spec=required_output_spec)
    return restrict_package_projection(projection, readiness)


def _build_readiness_projection(
    readiness: Mapping[str, Any] | None,
    *,
    price_amount_cents: int,
    price_currency: str,
    state_hash: str,
    required_output_spec: SpecialOfferOutputSpec = RUNTIME_REQUIRED_OUTPUT_SPEC,
) -> dict[str, Any]:
    if readiness is None:
        return _unprepared_projection(
            price_amount_cents=price_amount_cents,
            price_currency=price_currency,
            required_output_spec=required_output_spec,
        )

    if "usable_selected_key_art" in readiness:
        return _build_canonical_readiness_projection(
            readiness,
            price_amount_cents=price_amount_cents,
            price_currency=price_currency,
            required_output_spec=required_output_spec,
        )

    lifecycle_status = str(readiness.get("lifecycle_status") or "draft").strip().lower()
    prepared_state_hash = str(readiness.get("prepared_state_hash") or "").strip()
    current_state_hash = str(readiness.get("state_hash") or state_hash).strip()
    base_image_current = bool(readiness.get("image_current"))
    output_metadata = output_metadata_from_mapping(
        readiness,
        version_key="active_compositor_version",
        width_key="active_output_width",
        height_key="active_output_height",
        aspect_key="active_output_aspect_ratio",
    )
    output_row = {
        "compositor_version": output_metadata["compositor_version"],
        "output_width": output_metadata["output_width"],
        "output_height": output_metadata["output_height"],
        "active_output_source_art_generation_id": readiness.get(
            "active_output_source_art_generation_id"
        ),
        "active_source_art_generation_id": readiness.get(
            "active_source_art_generation_id"
        ),
    }
    output_matches_required = output_matches_runtime_currentness(
        output_row,
        required_spec=required_output_spec,
    )
    image_current = base_image_current and output_matches_required
    image_blocked_reason = image_stale_reason_for_output(
        output_row if readiness.get("active_output_id") is not None else None,
        base_image_current=base_image_current,
        required_spec=required_output_spec,
    )
    sellable = bool(readiness.get("sellable"))
    has_product = bool(str(readiness.get("stripe_product_id") or "").strip())
    has_price = bool(str(readiness.get("active_stripe_price_id") or "").strip())
    product_title_ready = bool(readiness.get("product_title_ready"))
    product_description_ready = bool(readiness.get("product_description_ready"))
    product_surface_ready_for_prepare = bool(
        readiness.get("product_surface_ready_for_prepare")
    )
    product_surface_ready_for_discovery = bool(
        readiness.get("product_surface_ready_for_discovery")
    )
    prepared = (
        bool(prepared_state_hash)
        and prepared_state_hash == current_state_hash
        and readiness.get("prepared_at") is not None
    )
    governed_key_art_current = _governed_key_art_current(readiness)
    activation_blocked_reason = _activation_blocked_reason(
        lifecycle_status=lifecycle_status,
        prepared=prepared,
        product_title_ready=product_title_ready,
        product_surface_ready_for_discovery=product_surface_ready_for_discovery,
        image_current=image_current,
        image_blocked_reason=image_blocked_reason,
        governed_key_art_current=governed_key_art_current,
        has_product=has_product,
        has_price=has_price,
        sellable=sellable,
    )
    activation_ready = (
        lifecycle_status in {"prepared", "active"} and activation_blocked_reason is None
    )
    checkout_ready = (
        lifecycle_status == "active"
        and activation_ready
        and bool(readiness.get("checkout_ready"))
        and image_current
    )

    if lifecycle_status == "archived":
        commerce_status = "inactive"
        blocked_reason = "offer_not_active"
    elif not product_title_ready:
        commerce_status = "product_title_required"
        blocked_reason = "product_title_required"
    elif lifecycle_status == "draft":
        commerce_status = "prepare_required"
        blocked_reason = "prepare_required"
    elif checkout_ready:
        commerce_status = "checkout_ready"
        blocked_reason = None
    elif lifecycle_status == "prepared" and activation_ready:
        commerce_status = "activation_required"
        blocked_reason = "activation_required"
    elif not image_current:
        commerce_status = image_blocked_reason
        blocked_reason = image_blocked_reason
    elif not product_surface_ready_for_discovery:
        commerce_status = "package_description_not_current"
        blocked_reason = "package_description_not_current"
    elif not governed_key_art_current:
        commerce_status = "campaign_reference_not_ready"
        blocked_reason = "campaign_reference_not_ready"
    elif not has_product or not has_price:
        commerce_status = "stripe_mapping_required"
        blocked_reason = "stripe_mapping_required"
    elif not prepared:
        commerce_status = "prepare_required"
        blocked_reason = "prepare_required"
    elif not sellable:
        commerce_status = "not_sellable"
        blocked_reason = "not_sellable"
    else:
        commerce_status = "prepare_required"
        blocked_reason = "prepare_required"

    return {
        "sellable": sellable,
        "checkout_ready": checkout_ready,
        "activation_ready": activation_ready,
        "activation_blocked_reason": activation_blocked_reason,
        "prepared": prepared,
        "prepared_at": readiness.get("prepared_at"),
        "price_currency": str(price_currency or "").strip().lower(),
        "formatted_price": format_special_offer_price(
            amount_cents=price_amount_cents,
            price_currency=price_currency,
        ),
        "product_title_ready": product_title_ready,
        "product_description_ready": product_description_ready,
        "product_surface_ready_for_prepare": product_surface_ready_for_prepare,
        "product_surface_ready_for_discovery": product_surface_ready_for_discovery,
        "image_current": image_current,
        "image_blocked_reason": None if image_current else image_blocked_reason,
        "active_compositor_version": output_metadata["compositor_version"],
        "active_output_width": output_metadata["output_width"],
        "active_output_height": output_metadata["output_height"],
        "active_output_aspect_ratio": output_metadata["aspect_ratio"],
        "active_output_source_art_generation_id": _optional_text(
            readiness.get("active_output_source_art_generation_id")
        ),
        "active_source_art_generation_id": _optional_text(
            readiness.get("active_source_art_generation_id")
        ),
        "active_source_art_profile": _optional_text(
            readiness.get("active_source_art_profile")
        ),
        "active_source_art_input_hash": _optional_text(
            readiness.get("active_source_art_input_hash")
        ),
        "required_compositor_version": required_output_spec.compositor_version,
        "required_output_width": required_output_spec.output_width,
        "required_output_height": required_output_spec.output_height,
        "required_output_aspect_ratio": required_output_spec.aspect_ratio,
        "commerce_status": commerce_status,
        "blocked_reason": blocked_reason,
    }


def _build_canonical_readiness_projection(
    readiness: Mapping[str, Any],
    *,
    price_amount_cents: int,
    price_currency: str,
    required_output_spec: SpecialOfferOutputSpec,
) -> dict[str, Any]:

    lifecycle_status = str(readiness.get("lifecycle_status") or "draft").strip().lower()
    usable_image = bool(readiness.get("usable_selected_key_art"))
    usable_description = bool(readiness.get("usable_package_description"))
    composite_current = bool(
        readiness.get("composite_current", readiness.get("usable_customer_composite"))
    )
    commerce_current = bool(readiness.get("commerce_mapping_current"))
    title_usable = bool(
        readiness.get(
            "title_usable",
            bool(str(readiness.get("product_title") or "").strip()),
        )
    )
    stripe_product_valid = bool(
        readiness.get(
            "stripe_product_valid",
            bool(str(readiness.get("stripe_product_id") or "").strip()),
        )
    )
    active_price_valid = bool(
        readiness.get(
            "active_price_valid",
            bool(str(readiness.get("active_stripe_price_id") or "").strip()),
        )
    )
    sellable = bool(readiness.get("stored_sellable", readiness.get("sellable")))
    lifecycle_eligible = bool(
        readiness.get(
            "lifecycle_eligible",
            lifecycle_status in {"prepared", "active"},
        )
    )
    checkout_ready = bool(readiness.get("checkout_ready")) and all(
        (
            lifecycle_status == "active",
            title_usable,
            usable_image,
            usable_description,
            composite_current,
            commerce_current,
            stripe_product_valid,
            active_price_valid,
            sellable,
        )
    )
    campaign_ready = bool(readiness.get("campaign_ready")) and all(
        (
            lifecycle_eligible,
            title_usable,
            usable_image,
            usable_description,
            commerce_current,
        )
    )
    discovery_ready = bool(readiness.get("discovery_ready")) and all(
        (
            lifecycle_status == "active",
            title_usable,
            usable_description,
            composite_current,
        )
    )
    blockers = [str(code) for code in (readiness.get("blocker_codes") or ())]
    composite_blocker = "special_offer_composite_stale"
    if not composite_current and composite_blocker not in blockers:
        try:
            commerce_index = blockers.index("special_offer_commerce_mapping_stale")
        except ValueError:
            blockers.append(composite_blocker)
        else:
            blockers.insert(commerce_index, composite_blocker)
    advisories = tuple(str(code) for code in (readiness.get("advisory_codes") or ()))
    primary_blocker = _optional_text(readiness.get("primary_blocker"))
    if not composite_current and primary_blocker in {
        None,
        "special_offer_commerce_mapping_stale",
    }:
        primary_blocker = composite_blocker
    if primary_blocker is None and blockers:
        primary_blocker = blockers[0]
    activation_ready = (
        lifecycle_eligible
        and title_usable
        and usable_image
        and usable_description
        and composite_current
        and commerce_current
        and stripe_product_valid
        and active_price_valid
        and sellable
    )

    output_metadata = output_metadata_from_mapping(
        readiness,
        version_key="active_compositor_version",
        width_key="active_output_width",
        height_key="active_output_height",
        aspect_key="active_output_aspect_ratio",
    )
    prepared = commerce_current
    if lifecycle_status == "archived":
        commerce_status = "inactive"
        blocked_reason = "offer_not_active"
    elif checkout_ready:
        commerce_status = "checkout_ready"
        blocked_reason = None
    elif lifecycle_status == "prepared" and campaign_ready and composite_current:
        commerce_status = "activation_required"
        blocked_reason = "activation_required"
    elif primary_blocker is not None:
        commerce_status = primary_blocker
        blocked_reason = primary_blocker
    elif not sellable:
        commerce_status = "not_sellable"
        blocked_reason = "not_sellable"
    else:
        commerce_status = "prepare_required"
        blocked_reason = "prepare_required"

    return {
        "sellable": sellable,
        "stored_sellable": sellable,
        **education_offer_facts(readiness),
        "checkout_ready": checkout_ready,
        "checkout_available": bool(readiness.get("checkout_available")),
        "campaign_ready": campaign_ready,
        "discovery_ready": discovery_ready,
        "activation_ready": activation_ready,
        "activation_blocked_reason": None
        if activation_ready
        else primary_blocker or blocked_reason,
        "prepared": prepared,
        "prepared_at": readiness.get("commerce_prepared_at")
        or readiness.get("prepared_at"),
        "price_currency": str(price_currency or "").strip().lower(),
        "formatted_price": format_special_offer_price(
            amount_cents=price_amount_cents,
            price_currency=price_currency,
        ),
        "lifecycle_eligible": lifecycle_eligible,
        "product_title_ready": title_usable,
        "title_usable": title_usable,
        "product_description_ready": usable_description,
        "product_surface_ready_for_prepare": title_usable,
        "product_surface_ready_for_discovery": title_usable and usable_description,
        "usable_image": usable_image,
        "usable_selected_key_art": usable_image,
        "usable_image_source_kind": _optional_text(
            readiness.get("usable_image_source_kind")
        ),
        "usable_image_playback_object_path": _optional_text(
            readiness.get("usable_image_playback_object_path")
        ),
        "image_failure_reason": _optional_text(readiness.get("image_failure_reason")),
        "usable_package_description": usable_description,
        "package_description_source_kind": _optional_text(
            readiness.get("package_description_source_kind")
        ),
        "usable_package_description_text": _optional_text(
            readiness.get("usable_package_description_text")
        ),
        "package_failure_reason": _optional_text(
            readiness.get("package_failure_reason")
        ),
        "generation_context_stale": bool(readiness.get("generation_context_stale")),
        # Compatibility: image_current has meant the customer-facing composite
        # since slot 0159.  Raw key art has its own explicit fact above.
        "image_current": composite_current,
        "image_required": not composite_current,
        "composite_current": composite_current,
        "composite_blocker": _optional_text(readiness.get("composite_blocker")),
        "image_blocked_reason": None
        if composite_current
        else _optional_text(readiness.get("composite_blocker"))
        or "special_offer_composite_stale",
        "commerce_mapping_current": commerce_current,
        "stripe_product_valid": stripe_product_valid,
        "active_price_valid": active_price_valid,
        "blocker_codes": list(blockers),
        "campaign_blocker_codes": [
            str(code) for code in (readiness.get("campaign_blocker_codes") or ())
        ],
        "advisory_codes": list(advisories),
        "primary_blocker": primary_blocker,
        "active_compositor_version": output_metadata["compositor_version"],
        "active_output_width": output_metadata["output_width"],
        "active_output_height": output_metadata["output_height"],
        "active_output_aspect_ratio": output_metadata["aspect_ratio"],
        "active_output_source_art_generation_id": _optional_text(
            readiness.get("active_output_source_art_generation_id")
        ),
        "active_source_art_generation_id": _optional_text(
            readiness.get("active_source_art_generation_id")
        ),
        "active_source_art_profile": _optional_text(
            readiness.get("active_source_art_profile")
        ),
        "active_source_art_input_hash": _optional_text(
            readiness.get("active_source_art_input_hash")
        ),
        "required_compositor_version": required_output_spec.compositor_version,
        "required_output_width": required_output_spec.output_width,
        "required_output_height": required_output_spec.output_height,
        "required_output_aspect_ratio": required_output_spec.aspect_ratio,
        "commerce_status": commerce_status,
        "blocked_reason": blocked_reason,
    }


def _unprepared_projection(
    *,
    price_amount_cents: int,
    price_currency: str,
    required_output_spec: SpecialOfferOutputSpec = RUNTIME_REQUIRED_OUTPUT_SPEC,
) -> dict[str, Any]:
    return {
        "sellable": False,
        "checkout_ready": False,
        "activation_ready": False,
        "activation_blocked_reason": "activation_requires_prepared",
        "prepared": False,
        "prepared_at": None,
        "price_currency": str(price_currency or "").strip().lower(),
        "formatted_price": format_special_offer_price(
            amount_cents=price_amount_cents,
            price_currency=price_currency,
        ),
        "product_title_ready": False,
        "product_description_ready": False,
        "product_surface_ready_for_prepare": False,
        "product_surface_ready_for_discovery": False,
        "image_current": False,
        "image_blocked_reason": IMAGE_REQUIRED,
        "active_compositor_version": None,
        "active_output_width": None,
        "active_output_height": None,
        "active_output_aspect_ratio": None,
        "active_output_source_art_generation_id": None,
        "active_source_art_generation_id": None,
        "active_source_art_profile": None,
        "active_source_art_input_hash": None,
        "required_compositor_version": required_output_spec.compositor_version,
        "required_output_width": required_output_spec.output_width,
        "required_output_height": required_output_spec.output_height,
        "required_output_aspect_ratio": required_output_spec.aspect_ratio,
        "commerce_status": "prepare_required",
        "blocked_reason": "prepare_required",
    }


def _activation_blocked_reason(
    *,
    lifecycle_status: str,
    prepared: bool,
    product_title_ready: bool,
    product_surface_ready_for_discovery: bool,
    image_current: bool,
    image_blocked_reason: str | None,
    governed_key_art_current: bool,
    has_product: bool,
    has_price: bool,
    sellable: bool,
) -> str | None:
    if lifecycle_status == "archived":
        return "offer_not_active"
    if not prepared:
        return "activation_requires_prepared"
    if not product_title_ready:
        return "product_title_required"
    if not product_surface_ready_for_discovery:
        return "package_description_not_current"
    if not image_current:
        return image_blocked_reason or IMAGE_REQUIRED
    if not governed_key_art_current:
        return "campaign_reference_not_ready"
    if not has_product or not has_price:
        return "stripe_mapping_required"
    if not sellable:
        return "not_sellable"
    return None


def _governed_key_art_current(readiness: Mapping[str, Any]) -> bool:
    output_generation_id = _optional_text(
        readiness.get("active_output_source_art_generation_id")
    )
    active_generation_id = _optional_text(
        readiness.get("active_source_art_generation_id")
    )
    return (
        output_generation_id is not None
        and active_generation_id is not None
        and output_generation_id == active_generation_id
        and _optional_text(readiness.get("active_source_art_profile")) is not None
        and _optional_text(readiness.get("active_source_art_input_hash")) is not None
    )


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


__all__ = [
    "build_readiness_projection",
    "format_special_offer_price",
]
