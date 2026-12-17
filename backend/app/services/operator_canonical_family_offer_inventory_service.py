from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import os
from typing import Any

from psycopg.rows import dict_row

from ..db import pool
from ..schemas.operator_canonical_family_offer_inventory import (
    CanonicalFamilyOfferBindingProjection,
    CanonicalFamilyOfferBindingSummary,
    CanonicalFamilyOfferCommerceInventoryProjection,
    CanonicalFamilyOfferCourseProjection,
    CanonicalFamilyOfferInventoryFamilyRow,
    CanonicalFamilyOfferInventoryStatus,
    CanonicalFamilyOfferReadinessSummary,
    CanonicalFamilyOfferSpecialOfferProjection,
    CanonicalFamilyOfferStripeSummary,
)


_INTRO_SOURCES = frozenset({"intro", "intro_enrollment"})
_PREMIUM_PURCHASE_SOURCE = "purchase"


@dataclass(slots=True)
class _FamilyRecord:
    course_group_id: str
    family_name: str
    teacher_id: str | None
    courses: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class _OfferRecord:
    special_offer_id: str
    title: str | None
    teacher_id: str | None
    lifecycle_status: str | None
    sellable: bool
    checkout_ready: bool
    price_amount_cents: int | None
    price_currency: str | None
    state_hash: str | None
    product_description: str | None
    product_tagline: str | None
    product_description_hash: str | None
    package_description_generation_id: str | None
    package_description_generated_text_hash: str | None
    package_description_candidate_generation_id: str | None
    package_description_candidate_moderation_event_id: str | None
    package_description_candidate_generated_text_hash: str | None
    package_description_candidate_moderation_status: str | None
    package_description_candidate_audit_id: str | None
    package_description_candidate_audit_action_id: str | None
    package_description_candidate_audit_plan_digest: str | None
    package_description_candidate_audit_idempotency_key_hash: str | None
    package_description_generation_complete: bool
    product_summary_generation_id: str | None
    product_summary_generated_text_hash: str | None
    product_summary_generated_text_length: int | None
    product_summary_audit_id: str | None
    product_summary_audit_action_id: str | None
    product_summary_audit_plan_digest: str | None
    product_summary_audit_idempotency_key_hash: str | None
    product_summary_generation_complete: bool
    product_title_ready: bool
    product_description_ready: bool
    image_current: bool
    key_art_generation_id: str | None
    key_art_source_media_asset_id: str | None
    key_art_moderation_event_id: str | None
    key_art_moderation_status: str | None
    key_art_generation_audit_id: str | None
    key_art_generation_audit_action_id: str | None
    key_art_generation_audit_plan_digest: str | None
    key_art_generation_audit_idempotency_key_hash: str | None
    key_art_generation_complete: bool
    key_art_current_generation_id: str | None
    key_art_current_source_media_asset_id: str | None
    key_art_current_binding_event_sequence: int | None
    key_art_current_moderation_status: str | None
    composite_output_id: str | None
    composite_media_asset_id: str | None
    composite_source_art_generation_id: str | None
    composite_state_hash: str | None
    prepared_current: bool
    stripe_product_id: str | None
    active_stripe_price_id: str | None
    stripe_product_mapped: bool
    active_price_mapped: bool
    provider_price_mapping_exists: bool
    package_courses: list[dict[str, Any]] = field(default_factory=list)
    offer_class: str | None = None


@dataclass(frozen=True, slots=True)
class _CloneLineageRecord:
    course_group_id: str
    source_archived_special_offer_id: str
    cloned_special_offer_id: str
    plan_digest: str
    action_id: str
    idempotency_key_hash: str
    result: str


async def build_canonical_family_offer_commerce_inventory(
    *,
    conn: Any | None = None,
    generated_at: datetime | None = None,
    environment: str | None = None,
) -> CanonicalFamilyOfferCommerceInventoryProjection:
    generated = generated_at or datetime.now(timezone.utc)
    if conn is not None:
        row_sets = await _read_inventory_row_sets(conn)
    else:
        async with pool.connection() as active_conn:  # type: ignore[attr-defined]
            row_sets = await _read_inventory_row_sets(active_conn)
            await active_conn.commit()

    return build_canonical_family_offer_commerce_inventory_from_rows(
        family_course_rows=row_sets["family_course_rows"],
        special_offer_package_rows=row_sets["special_offer_package_rows"],
        family_binding_rows=row_sets["family_binding_rows"],
        clone_lineage_rows=row_sets["clone_lineage_rows"],
        generated_at=generated,
        environment=environment or _runtime_environment(),
    )


def build_canonical_family_offer_commerce_inventory_from_rows(
    *,
    family_course_rows: Sequence[Mapping[str, Any]],
    special_offer_package_rows: Sequence[Mapping[str, Any]],
    family_binding_rows: Sequence[Mapping[str, Any]],
    clone_lineage_rows: Sequence[Mapping[str, Any]] | None = None,
    generated_at: datetime,
    environment: str,
) -> CanonicalFamilyOfferCommerceInventoryProjection:
    families = _group_families(family_course_rows)
    offers = _group_offers(special_offer_package_rows)
    bindings_by_family = _group_bindings_by_family(family_binding_rows)
    lineages_by_family = _group_clone_lineages_by_family(clone_lineage_rows or [])

    family_rows = [
        _family_inventory_row(
            family,
            offers=offers,
            family_bindings=bindings_by_family.get(family_id, []),
            clone_lineages=lineages_by_family.get(family_id, []),
        )
        for family_id, family in sorted(
            families.items(),
            key=lambda item: (item[1].family_name.lower(), item[0]),
        )
    ]
    return CanonicalFamilyOfferCommerceInventoryProjection(
        generated_at=generated_at,
        environment=environment,
        total_family_count=len(family_rows),
        eligible_family_count=sum(
            1 for row in family_rows if row.eligible_for_family_offer
        ),
        ready_family_count=sum(1 for row in family_rows if row.inventory_status == "ready"),
        family_rows=family_rows,
    )


async def _read_inventory_row_sets(conn: Any) -> dict[str, list[dict[str, Any]]]:
    return {
        "family_course_rows": await _fetch_all(conn, _FAMILY_COURSE_QUERY),
        "special_offer_package_rows": await _fetch_all(
            conn,
            _SPECIAL_OFFER_PACKAGE_QUERY,
        ),
        "family_binding_rows": await _fetch_all(conn, _FAMILY_BINDING_QUERY),
        "clone_lineage_rows": await _fetch_all(conn, _CLONE_LINEAGE_QUERY),
    }


async def _fetch_all(conn: Any, query: str) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query)
        rows = await cur.fetchall()
    return [dict(row) for row in rows or []]


def _group_families(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, _FamilyRecord]:
    families: dict[str, _FamilyRecord] = {}
    for row in rows:
        course_group_id = _required_text(row.get("course_group_id"))
        family = families.setdefault(
            course_group_id,
            _FamilyRecord(
                course_group_id=course_group_id,
                family_name=_text(row.get("family_name")) or "Course Family",
                teacher_id=_text(row.get("family_teacher_id")),
            ),
        )
        course_id = _text(row.get("course_id"))
        if course_id is None:
            continue
        family.courses.append(dict(row))
    return families


def _group_offers(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, _OfferRecord]:
    offers: dict[str, _OfferRecord] = {}
    for row in rows:
        special_offer_id = _text(row.get("special_offer_id"))
        if special_offer_id is None:
            continue
        offer = offers.setdefault(
            special_offer_id,
            _OfferRecord(
                special_offer_id=special_offer_id,
                title=_text(row.get("product_title")),
                teacher_id=_text(row.get("special_offer_teacher_id")),
                offer_class=_text(row.get("offer_class")),
                lifecycle_status=_text(row.get("lifecycle_status")),
                sellable=_bool(row.get("sellable")),
                checkout_ready=_bool(row.get("checkout_ready")),
                price_amount_cents=_int_or_none(row.get("price_amount_cents")),
                price_currency=_text(row.get("price_currency")),
                state_hash=_text(row.get("state_hash")),
                product_description=_text(row.get("product_description")),
                product_tagline=_text(row.get("product_tagline")),
                product_description_hash=_sha256_text(
                    _text(row.get("product_description"))
                ),
                package_description_generation_id=_text(
                    row.get("package_description_generation_id")
                ),
                package_description_generated_text_hash=_text(
                    row.get("package_description_generated_text_hash")
                ),
                package_description_candidate_generation_id=_text(
                    row.get("package_description_candidate_generation_id")
                ),
                package_description_candidate_moderation_event_id=_text(
                    row.get("package_description_candidate_moderation_event_id")
                ),
                package_description_candidate_generated_text_hash=_text(
                    row.get("package_description_candidate_generated_text_hash")
                ),
                package_description_candidate_moderation_status=_text(
                    row.get("package_description_candidate_moderation_status")
                ),
                package_description_candidate_audit_id=_text(
                    row.get("package_description_candidate_audit_id")
                ),
                package_description_candidate_audit_action_id=_text(
                    row.get("package_description_candidate_audit_action_id")
                ),
                package_description_candidate_audit_plan_digest=_text(
                    row.get("package_description_candidate_audit_plan_digest")
                ),
                package_description_candidate_audit_idempotency_key_hash=_text(
                    row.get(
                        "package_description_candidate_audit_idempotency_key_hash"
                    )
                ),
                package_description_generation_complete=_bool(
                    row.get("package_description_generation_complete")
                ),
                product_summary_generation_id=_text(
                    row.get("product_summary_generation_id")
                ),
                product_summary_generated_text_hash=_text(
                    row.get("product_summary_generated_text_hash")
                ),
                product_summary_generated_text_length=_int_or_none(
                    row.get("product_summary_generated_text_length")
                ),
                product_summary_audit_id=_text(row.get("product_summary_audit_id")),
                product_summary_audit_action_id=_text(
                    row.get("product_summary_audit_action_id")
                ),
                product_summary_audit_plan_digest=_text(
                    row.get("product_summary_audit_plan_digest")
                ),
                product_summary_audit_idempotency_key_hash=_text(
                    row.get("product_summary_audit_idempotency_key_hash")
                ),
                product_summary_generation_complete=_bool(
                    row.get("product_summary_generation_complete")
                ),
                product_title_ready=_bool(row.get("product_title_ready")),
                product_description_ready=_bool(
                    row.get("product_description_ready")
                ),
                image_current=_bool(row.get("image_current")),
                key_art_generation_id=_text(row.get("key_art_generation_id")),
                key_art_source_media_asset_id=_text(
                    row.get("key_art_source_media_asset_id")
                ),
                key_art_moderation_event_id=_text(
                    row.get("key_art_moderation_event_id")
                ),
                key_art_moderation_status=_text(
                    row.get("key_art_moderation_status")
                ),
                key_art_generation_audit_id=_text(
                    row.get("key_art_generation_audit_id")
                ),
                key_art_generation_audit_action_id=_text(
                    row.get("key_art_generation_audit_action_id")
                ),
                key_art_generation_audit_plan_digest=_text(
                    row.get("key_art_generation_audit_plan_digest")
                ),
                key_art_generation_audit_idempotency_key_hash=_text(
                    row.get("key_art_generation_audit_idempotency_key_hash")
                ),
                key_art_generation_complete=_bool(
                    row.get("key_art_generation_complete")
                ),
                key_art_current_generation_id=_text(
                    row.get("key_art_current_generation_id")
                ),
                key_art_current_source_media_asset_id=_text(
                    row.get("key_art_current_source_media_asset_id")
                ),
                key_art_current_binding_event_sequence=_int_or_none(
                    row.get("key_art_current_binding_event_sequence")
                ),
                key_art_current_moderation_status=_text(
                    row.get("key_art_current_moderation_status")
                ),
                composite_output_id=_text(row.get("composite_output_id")),
                composite_media_asset_id=_text(row.get("composite_media_asset_id")),
                composite_source_art_generation_id=_text(
                    row.get("composite_source_art_generation_id")
                ),
                composite_state_hash=_text(row.get("composite_state_hash")),
                prepared_current=_bool(row.get("prepared_current")),
                stripe_product_id=_text(row.get("stripe_product_id")),
                active_stripe_price_id=_text(row.get("active_stripe_price_id")),
                stripe_product_mapped=_text(row.get("stripe_product_id")) is not None,
                active_price_mapped=_text(row.get("active_stripe_price_id"))
                is not None,
                provider_price_mapping_exists=_bool(
                    row.get("provider_price_mapping_exists")
                ),
            ),
        )
        course_id = _text(row.get("package_course_id"))
        if course_id is not None:
            offer.package_courses.append(dict(row))
    return offers


def _group_bindings_by_family(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        course_group_id = _text(row.get("course_group_id"))
        if course_group_id is None:
            continue
        grouped.setdefault(course_group_id, []).append(dict(row))
    return grouped


def _group_clone_lineages_by_family(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, list[_CloneLineageRecord]]:
    grouped: dict[str, list[_CloneLineageRecord]] = {}
    seen: set[tuple[str, str, str, str]] = set()
    for row in rows:
        course_group_id = _text(row.get("course_group_id"))
        source_id = _text(row.get("source_archived_special_offer_id"))
        clone_id = _text(row.get("cloned_special_offer_id"))
        plan_digest = _text(row.get("plan_digest"))
        action_id = _text(row.get("action_id"))
        idempotency_key_hash = _text(row.get("idempotency_key_hash"))
        result = _text(row.get("result"))
        if (
            course_group_id is None
            or source_id is None
            or clone_id is None
            or plan_digest is None
            or action_id is None
            or idempotency_key_hash is None
            or result not in {"created", "already_exists"}
            or len(plan_digest) != 64
            or len(idempotency_key_hash) != 64
        ):
            continue
        key = (course_group_id, source_id, clone_id, idempotency_key_hash)
        if key in seen:
            continue
        seen.add(key)
        grouped.setdefault(course_group_id, []).append(
            _CloneLineageRecord(
                course_group_id=course_group_id,
                source_archived_special_offer_id=source_id,
                cloned_special_offer_id=clone_id,
                plan_digest=plan_digest,
                action_id=action_id,
                idempotency_key_hash=idempotency_key_hash,
                result=result,
            )
        )
    for records in grouped.values():
        records.sort(
            key=lambda item: (
                item.source_archived_special_offer_id,
                item.cloned_special_offer_id,
                item.plan_digest,
                item.action_id,
            )
        )
    return grouped


def _family_inventory_row(
    family: _FamilyRecord,
    *,
    offers: Mapping[str, _OfferRecord],
    family_bindings: Sequence[Mapping[str, Any]],
    clone_lineages: Sequence[_CloneLineageRecord],
) -> CanonicalFamilyOfferInventoryFamilyRow:
    intro_courses = [
        _course_projection(row)
        for row in _sorted_course_rows(family.courses)
        if _text(row.get("required_enrollment_source")) in _INTRO_SOURCES
    ]
    premium_courses = [
        _course_projection(row)
        for row in _sorted_course_rows(family.courses)
        if _text(row.get("required_enrollment_source")) == _PREMIUM_PURCHASE_SOURCE
    ]
    eligible = bool(intro_courses) and bool(premium_courses)

    family_offer_records = _offers_for_family(
        family.course_group_id,
        offers=offers,
        family_bindings=family_bindings,
    )
    projected_offers = [
        _offer_projection(
            offer,
            course_group_id=family.course_group_id,
            clone_lineages=clone_lineages,
        )
        for offer in family_offer_records
    ]
    projected_bindings = [_binding_projection(row) for row in family_bindings]
    package_course_ids = _unique_texts(
        course_id
        for offer in family_offer_records
        for course_id in _offer_package_course_ids(offer)
    )
    status = _inventory_status(
        eligible=eligible,
        course_group_id=family.course_group_id,
        offers=family_offer_records,
        family_bindings=family_bindings,
        offers_by_id=offers,
    )
    return CanonicalFamilyOfferInventoryFamilyRow(
        course_group_id=family.course_group_id,
        family_name=family.family_name,
        teacher_id=family.teacher_id,
        intro_courses=intro_courses,
        premium_purchase_courses=premium_courses,
        eligible_for_family_offer=eligible,
        existing_special_offers=projected_offers,
        package_course_ids=package_course_ids,
        readiness_summary=_readiness_summary(family_offer_records),
        stripe_summary=_stripe_summary(family_offer_records),
        binding_summary=_binding_summary(projected_bindings),
        inventory_status=status,
    )


def _offers_for_family(
    course_group_id: str,
    *,
    offers: Mapping[str, _OfferRecord],
    family_bindings: Sequence[Mapping[str, Any]],
) -> list[_OfferRecord]:
    binding_offer_ids = {
        offer_id
        for offer_id in (_text(row.get("special_offer_id")) for row in family_bindings)
        if offer_id is not None
    }
    matched = [
        offer
        for offer in offers.values()
        if offer.special_offer_id in binding_offer_ids
        or course_group_id in _offer_package_course_group_ids(offer)
    ]
    return sorted(matched, key=lambda offer: offer.special_offer_id)


def _course_projection(row: Mapping[str, Any]) -> CanonicalFamilyOfferCourseProjection:
    return CanonicalFamilyOfferCourseProjection(
        course_id=_required_text(row.get("course_id")),
        title=_text(row.get("course_title")),
        slug=_text(row.get("course_slug")),
        group_position=_int_or_none(row.get("group_position")),
        required_enrollment_source=_text(row.get("required_enrollment_source")),
        visibility=_text(row.get("visibility")),
        content_ready=_bool(row.get("content_ready")),
        sellable=_bool(row.get("course_sellable")),
        price_amount_cents=_int_or_none(row.get("course_price_amount_cents")),
        price_currency=_text(row.get("course_price_currency")),
    )


def _offer_projection(
    offer: _OfferRecord,
    *,
    course_group_id: str,
    clone_lineages: Sequence[_CloneLineageRecord],
) -> CanonicalFamilyOfferSpecialOfferProjection:
    package_course_ids = _offer_package_course_ids(offer)
    package_group_ids = _offer_package_course_group_ids(offer)
    contains_intro = any(
        _text(row.get("package_required_enrollment_source")) in _INTRO_SOURCES
        for row in offer.package_courses
    )
    lineage = _lineage_for_offer(offer, clone_lineages=clone_lineages)
    return CanonicalFamilyOfferSpecialOfferProjection(
        special_offer_id=offer.special_offer_id,
        title=offer.title,
        teacher_id=offer.teacher_id,
        offer_class=offer.offer_class,
        lifecycle_status=offer.lifecycle_status,
        sellable=offer.sellable,
        checkout_ready=offer.checkout_ready,
        price_amount_cents=offer.price_amount_cents,
        price_currency=offer.price_currency,
        state_hash=offer.state_hash,
        product_description=offer.product_description,
        product_tagline=offer.product_tagline,
        product_description_hash=offer.product_description_hash,
        package_description_generation_id=offer.package_description_generation_id,
        package_description_generated_text_hash=(
            offer.package_description_generated_text_hash
        ),
        package_description_product_field_current=(
            offer.product_description_hash is not None
            and offer.package_description_generated_text_hash is not None
            and offer.product_description_hash
            == offer.package_description_generated_text_hash
        ),
        package_description_candidate_generation_id=(
            offer.package_description_candidate_generation_id
        ),
        package_description_candidate_moderation_event_id=(
            offer.package_description_candidate_moderation_event_id
        ),
        package_description_candidate_generated_text_hash=(
            offer.package_description_candidate_generated_text_hash
        ),
        package_description_candidate_moderation_status=(
            offer.package_description_candidate_moderation_status
        ),
        package_description_candidate_audit_id=(
            offer.package_description_candidate_audit_id
        ),
        package_description_candidate_audit_action_id=(
            offer.package_description_candidate_audit_action_id
        ),
        package_description_candidate_audit_plan_digest=(
            offer.package_description_candidate_audit_plan_digest
        ),
        package_description_candidate_audit_idempotency_key_hash=(
            offer.package_description_candidate_audit_idempotency_key_hash
        ),
        package_description_generation_complete=(
            offer.package_description_generation_complete
        ),
        product_summary_generation_id=offer.product_summary_generation_id,
        product_summary_generated_text_hash=(
            offer.product_summary_generated_text_hash
        ),
        product_summary_generated_text_length=(
            offer.product_summary_generated_text_length
        ),
        product_summary_audit_id=offer.product_summary_audit_id,
        product_summary_audit_action_id=offer.product_summary_audit_action_id,
        product_summary_audit_plan_digest=offer.product_summary_audit_plan_digest,
        product_summary_audit_idempotency_key_hash=(
            offer.product_summary_audit_idempotency_key_hash
        ),
        product_summary_generation_complete=(
            offer.product_summary_generation_complete
        ),
        product_summary_product_field_current=(
            offer.product_description_hash is not None
            and offer.product_summary_generated_text_hash is not None
            and offer.product_description_hash == offer.product_summary_generated_text_hash
        ),
        package_course_ids=package_course_ids,
        package_course_titles=_offer_package_course_titles(offer),
        package_course_group_ids=package_group_ids,
        contains_intro_course=contains_intro,
        contains_wrong_family_course=any(
            group_id != course_group_id for group_id in package_group_ids
        ),
        stripe_product_id=offer.stripe_product_id,
        active_stripe_price_id=offer.active_stripe_price_id,
        stripe_product_mapped=offer.stripe_product_mapped,
        active_price_mapped=offer.active_price_mapped,
        provider_price_mapping_exists=offer.provider_price_mapping_exists,
        product_title_ready=offer.product_title_ready,
        product_description_ready=offer.product_description_ready,
        image_current=offer.image_current,
        key_art_generation_id=offer.key_art_generation_id,
        key_art_source_media_asset_id=offer.key_art_source_media_asset_id,
        key_art_moderation_event_id=offer.key_art_moderation_event_id,
        key_art_moderation_status=offer.key_art_moderation_status,
        key_art_generation_audit_id=offer.key_art_generation_audit_id,
        key_art_generation_audit_action_id=offer.key_art_generation_audit_action_id,
        key_art_generation_audit_plan_digest=(
            offer.key_art_generation_audit_plan_digest
        ),
        key_art_generation_audit_idempotency_key_hash=(
            offer.key_art_generation_audit_idempotency_key_hash
        ),
        key_art_generation_complete=offer.key_art_generation_complete,
        key_art_current_generation_id=offer.key_art_current_generation_id,
        key_art_current_source_media_asset_id=(
            offer.key_art_current_source_media_asset_id
        ),
        key_art_current_binding_event_sequence=(
            offer.key_art_current_binding_event_sequence
        ),
        key_art_current_moderation_status=offer.key_art_current_moderation_status,
        composite_output_id=offer.composite_output_id,
        composite_media_asset_id=offer.composite_media_asset_id,
        composite_source_art_generation_id=offer.composite_source_art_generation_id,
        composite_state_hash=offer.composite_state_hash,
        prepared_current=offer.prepared_current,
        readiness_status="ready" if _offer_ready(offer) else "not_ready",
        is_clone_descendant=lineage["lineage_role"] == "clone_descendant",
        source_archived_special_offer_id=lineage["source_archived_special_offer_id"],
        clone_lineage_plan_digest=lineage["clone_lineage_plan_digest"],
        clone_lineage_action_id=lineage["clone_lineage_action_id"],
        clone_lineage_idempotency_key_hash=lineage[
            "clone_lineage_idempotency_key_hash"
        ],
        lineage_role=lineage["lineage_role"],
    )


def _lineage_for_offer(
    offer: _OfferRecord,
    *,
    clone_lineages: Sequence[_CloneLineageRecord],
) -> dict[str, str | None]:
    clone_lineage = next(
        (
            lineage
            for lineage in clone_lineages
            if lineage.cloned_special_offer_id == offer.special_offer_id
        ),
        None,
    )
    if clone_lineage is not None:
        return {
            "lineage_role": "clone_descendant",
            "source_archived_special_offer_id": (
                clone_lineage.source_archived_special_offer_id
            ),
            "clone_lineage_plan_digest": clone_lineage.plan_digest,
            "clone_lineage_action_id": clone_lineage.action_id,
            "clone_lineage_idempotency_key_hash": (
                clone_lineage.idempotency_key_hash
            ),
        }
    source_lineage = next(
        (
            lineage
            for lineage in clone_lineages
            if lineage.source_archived_special_offer_id == offer.special_offer_id
        ),
        None,
    )
    if source_lineage is not None:
        return {
            "lineage_role": "source_archived",
            "source_archived_special_offer_id": (
                source_lineage.source_archived_special_offer_id
            ),
            "clone_lineage_plan_digest": source_lineage.plan_digest,
            "clone_lineage_action_id": source_lineage.action_id,
            "clone_lineage_idempotency_key_hash": (
                source_lineage.idempotency_key_hash
            ),
        }
    return {
        "lineage_role": "standalone_candidate",
        "source_archived_special_offer_id": None,
        "clone_lineage_plan_digest": None,
        "clone_lineage_action_id": None,
        "clone_lineage_idempotency_key_hash": None,
    }


def _binding_projection(
    row: Mapping[str, Any],
) -> CanonicalFamilyOfferBindingProjection:
    return CanonicalFamilyOfferBindingProjection(
        binding_id=_required_text(row.get("binding_id")),
        course_group_id=_required_text(row.get("course_group_id")),
        special_offer_id=_required_text(row.get("special_offer_id")),
        package_id=_text(row.get("package_id")),
        campaign_id=_text(row.get("campaign_id")),
        binding_state=_required_text(row.get("binding_state")),
        rollout_state=_required_text(row.get("rollout_state")),
    )


def _readiness_summary(
    offers: Sequence[_OfferRecord],
) -> CanonicalFamilyOfferReadinessSummary:
    ready_count = sum(1 for offer in offers if _offer_ready(offer))
    return CanonicalFamilyOfferReadinessSummary(
        existing_offer_count=len(offers),
        active_offer_count=sum(
            1 for offer in offers if _normalized_status(offer.lifecycle_status) == "active"
        ),
        archived_offer_count=sum(
            1
            for offer in offers
            if _normalized_status(offer.lifecycle_status) == "archived"
        ),
        checkout_ready_offer_count=sum(1 for offer in offers if offer.checkout_ready),
        ready_offer_count=ready_count,
        offer_not_ready_count=len(offers) - ready_count,
    )


def _stripe_summary(offers: Sequence[_OfferRecord]) -> CanonicalFamilyOfferStripeSummary:
    mapped_count = sum(1 for offer in offers if _offer_stripe_ready(offer))
    return CanonicalFamilyOfferStripeSummary(
        mapped_offer_count=mapped_count,
        missing_stripe_offer_count=len(offers) - mapped_count,
    )


def _binding_summary(
    bindings: Sequence[CanonicalFamilyOfferBindingProjection],
) -> CanonicalFamilyOfferBindingSummary:
    return CanonicalFamilyOfferBindingSummary(
        binding_count=len(bindings),
        active_binding_count=sum(
            1 for binding in bindings if binding.binding_state == "active"
        ),
        dry_run_binding_count=sum(
            1 for binding in bindings if binding.rollout_state == "dry_run"
        ),
        write_binding_count=sum(
            1 for binding in bindings if binding.rollout_state == "write"
        ),
        disabled_binding_count=sum(
            1 for binding in bindings if binding.rollout_state == "disabled"
        ),
        bindings=list(bindings),
    )


def _inventory_status(
    *,
    eligible: bool,
    course_group_id: str,
    offers: Sequence[_OfferRecord],
    family_bindings: Sequence[Mapping[str, Any]],
    offers_by_id: Mapping[str, _OfferRecord],
) -> CanonicalFamilyOfferInventoryStatus:
    if not eligible:
        return "not_eligible"

    active_bindings = [
        row
        for row in family_bindings
        if _normalized_status(row.get("binding_state")) == "active"
    ]
    if len(active_bindings) > 1:
        return "needs_operator_decision"
    if len(active_bindings) == 1:
        offer_id = _text(active_bindings[0].get("special_offer_id"))
        offer = offers_by_id.get(offer_id or "")
        if offer is None:
            return "missing_offer"
        return _status_for_selected_offer(
            offer,
            course_group_id=course_group_id,
            missing_binding=False,
        )

    candidates = [
        offer for offer in offers if _offer_is_family_offer_candidate(offer)
    ]
    if not candidates:
        return "missing_offer"
    non_archived = [
        offer
        for offer in candidates
        if _normalized_status(offer.lifecycle_status) != "archived"
    ]
    if not non_archived:
        return "archived_offer_only"
    if len(non_archived) > 1:
        return "multiple_offer_candidates"

    return _status_for_selected_offer(
        non_archived[0],
        course_group_id=course_group_id,
        missing_binding=True,
    )


def _status_for_selected_offer(
    offer: _OfferRecord,
    *,
    course_group_id: str,
    missing_binding: bool,
) -> CanonicalFamilyOfferInventoryStatus:
    if not _offer_package_course_ids(offer):
        return "missing_package"
    if _offer_package_invalid_for_family(offer, course_group_id=course_group_id):
        return "offer_not_ready"
    if _normalized_status(offer.lifecycle_status) == "archived":
        return "archived_offer_only"
    if not _offer_stripe_ready(offer):
        return "stripe_missing"
    if not _offer_ready(offer):
        return "offer_not_ready"
    return "missing_binding" if missing_binding else "ready"


def _offer_is_family_offer_candidate(offer: _OfferRecord) -> bool:
    if not offer.package_courses:
        return False
    if any(
        _text(row.get("package_required_enrollment_source")) in _INTRO_SOURCES
        for row in offer.package_courses
    ):
        return False
    return len(_offer_package_course_group_ids(offer)) == 1


def _offer_package_invalid_for_family(
    offer: _OfferRecord,
    *,
    course_group_id: str,
) -> bool:
    package_group_ids = _offer_package_course_group_ids(offer)
    if package_group_ids != [course_group_id]:
        return True
    return any(
        _text(row.get("package_required_enrollment_source")) in _INTRO_SOURCES
        for row in offer.package_courses
    )


def _offer_ready(offer: _OfferRecord) -> bool:
    return (
        _normalized_status(offer.lifecycle_status) == "active"
        and offer.sellable
        and offer.checkout_ready
        and offer.product_title_ready
        and offer.product_description_ready
        and offer.image_current
        and offer.prepared_current
        and _offer_stripe_ready(offer)
        and bool(_offer_package_course_ids(offer))
    )


def _offer_stripe_ready(offer: _OfferRecord) -> bool:
    return (
        offer.stripe_product_mapped
        and offer.active_price_mapped
        and offer.provider_price_mapping_exists
    )


def _offer_package_course_ids(offer: _OfferRecord) -> list[str]:
    return _unique_texts(row.get("package_course_id") for row in offer.package_courses)


def _offer_package_course_titles(offer: _OfferRecord) -> list[str]:
    return _unique_texts(
        row.get("package_course_title") for row in offer.package_courses
    )


def _offer_package_course_group_ids(offer: _OfferRecord) -> list[str]:
    return _unique_texts(
        row.get("package_course_group_id") for row in offer.package_courses
    )


def _sorted_course_rows(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(
        rows,
        key=lambda row: (
            _int_or_none(row.get("group_position")) is None,
            _int_or_none(row.get("group_position")) or 0,
            _text(row.get("course_title")) or "",
            _text(row.get("course_id")) or "",
        ),
    )


def _unique_texts(values: Iterable[Any]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = _text(value)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _runtime_environment() -> str:
    return (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or "unknown"
    ).strip() or "unknown"


def _required_text(value: Any) -> str:
    normalized = _text(value)
    if normalized is None:
        raise ValueError("required inventory field missing")
    return normalized


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _sha256_text(value: str | None) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalized_status(value: Any) -> str:
    return str(value or "").strip().lower()


def _bool(value: Any) -> bool:
    return value is True


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


_FAMILY_COURSE_QUERY = """
    select
        cf.id::text as course_group_id,
        cf.name as family_name,
        cf.teacher_id::text as family_teacher_id,
        c.id::text as course_id,
        c.title as course_title,
        c.slug as course_slug,
        c.group_position,
        c.required_enrollment_source::text as required_enrollment_source,
        c.visibility::text as visibility,
        c.content_ready,
        c.sellable as course_sellable,
        c.price_amount_cents as course_price_amount_cents,
        c.price_currency as course_price_currency
    from app.course_families as cf
    left join app.courses as c
      on c.course_group_id = cf.id
    order by
        lower(cf.name) asc,
        cf.id asc,
        c.group_position asc nulls last,
        c.id asc nulls last
"""

_SPECIAL_OFFER_PACKAGE_QUERY = """
    with latest_package_description_candidate as (
        select distinct on (g.special_offer_id)
            g.special_offer_id,
            g.id::text as package_description_candidate_generation_id,
            g.generated_text_hash as package_description_candidate_generated_text_hash,
            me.id::text as package_description_candidate_moderation_event_id,
            me.moderation_status as package_description_candidate_moderation_status,
            bl.id::text as package_description_candidate_audit_id,
            bl.info ->> 'action_id'
                as package_description_candidate_audit_action_id,
            bl.info ->> 'plan_digest'
                as package_description_candidate_audit_plan_digest,
            bl.info ->> 'idempotency_key_hash'
                as package_description_candidate_audit_idempotency_key_hash,
            (
                g.generated_text_hash is not null
                and me.id is not null
                and me.moderation_status = 'approved'
                and bl.id is not null
                and nullif(bl.info ->> 'action_id', '') is not null
                and nullif(bl.info ->> 'plan_digest', '') is not null
                and nullif(bl.info ->> 'idempotency_key_hash', '') is not null
            ) as package_description_generation_complete
        from app.special_offer_package_description_generations as g
        left join lateral (
            select
                moderation.id,
                moderation.moderation_status
            from app.special_offer_package_description_moderation_events as moderation
            where moderation.generation_id = g.id
            order by moderation.event_sequence desc
            limit 1
        ) as me on true
        left join app.billing_logs as bl
          on bl.step = 'canonical_family_offer_generate_openai_description'
         and bl.info ->> 'special_offer_id' = g.special_offer_id::text
         and bl.info ->> 'generation_id' = g.id::text
         and bl.info ->> 'moderation_event_id' = me.id::text
         and bl.info ->> 'generated_text_hash' = g.generated_text_hash
         and bl.info ->> 'result' in ('created', 'already_exists')
        order by
            g.special_offer_id,
            g.generation_sequence desc,
            g.id asc
    ),
    latest_governed_key_art_generation as (
        select distinct on (g.special_offer_id)
            g.special_offer_id,
            g.id::text as key_art_generation_id,
            g.source_media_asset_id::text as key_art_source_media_asset_id,
            me.id::text as key_art_moderation_event_id,
            me.moderation_status as key_art_moderation_status,
            bl.id::text as key_art_generation_audit_id,
            bl.info ->> 'action_id' as key_art_generation_audit_action_id,
            bl.info ->> 'plan_digest' as key_art_generation_audit_plan_digest,
            bl.info ->> 'idempotency_key_hash'
                as key_art_generation_audit_idempotency_key_hash,
            (
                g.source_media_asset_id is not null
                and g.source_media_content_hash is not null
                and ma.id is not null
                and me.id is not null
                and me.moderation_status = 'approved'
                and bl.id is not null
                and nullif(bl.info ->> 'action_id', '') is not null
                and nullif(bl.info ->> 'plan_digest', '') is not null
                and nullif(bl.info ->> 'idempotency_key_hash', '') is not null
            ) as key_art_generation_complete
        from app.special_offer_key_art_generations as g
        join app.media_assets as ma
          on ma.id = g.source_media_asset_id
        left join lateral (
            select
                moderation.id,
                moderation.moderation_status
            from app.special_offer_key_art_moderation_events as moderation
            where moderation.generation_id = g.id
            order by moderation.event_sequence desc
            limit 1
        ) as me on true
        left join app.billing_logs as bl
          on bl.step = 'canonical_family_offer_generate_openai_image'
         and bl.info ->> 'special_offer_id' = g.special_offer_id::text
         and bl.info ->> 'generation_id' = g.id::text
         and bl.info ->> 'source_media_asset_id' = g.source_media_asset_id::text
         and bl.info ->> 'source_media_content_hash' = g.source_media_content_hash
         and bl.info ->> 'moderation_event_id' = me.id::text
         and bl.info ->> 'result' in ('created', 'already_exists')
        order by
            g.special_offer_id,
            g.created_at desc,
            g.id asc
    ),
    latest_product_summary_candidate as (
        select distinct on (bl.info ->> 'special_offer_id')
            bl.info ->> 'special_offer_id' as special_offer_id,
            bl.info ->> 'product_summary_generation_id'
                as product_summary_generation_id,
            bl.info ->> 'generated_summary_hash'
                as product_summary_generated_text_hash,
            case
                when (bl.info ->> 'generated_summary_length') ~ '^[0-9]+$'
                then (bl.info ->> 'generated_summary_length')::integer
                else null
            end as product_summary_generated_text_length,
            bl.id::text as product_summary_audit_id,
            bl.info ->> 'action_id' as product_summary_audit_action_id,
            bl.info ->> 'plan_digest' as product_summary_audit_plan_digest,
            bl.info ->> 'idempotency_key_hash'
                as product_summary_audit_idempotency_key_hash,
            (
                nullif(bl.info ->> 'product_summary_generation_id', '') is not null
                and nullif(bl.info ->> 'generated_summary_hash', '') is not null
                and nullif(bl.info ->> 'generated_summary_length', '') is not null
                and (bl.info ->> 'generated_summary_length') ~ '^[0-9]+$'
                and (bl.info ->> 'generated_summary_length')::integer between 1 and 600
                and nullif(bl.info ->> 'action_id', '') is not null
                and nullif(bl.info ->> 'plan_digest', '') is not null
                and nullif(bl.info ->> 'idempotency_key_hash', '') is not null
            ) as product_summary_generation_complete
        from app.billing_logs as bl
        where bl.step = 'canonical_family_offer_generate_openai_product_summary'
          and bl.info ->> 'result' in ('created', 'already_exists')
          and nullif(bl.info ->> 'special_offer_id', '') is not null
        order by
            bl.info ->> 'special_offer_id',
            bl.created_at desc,
            bl.id asc
    )
    select
        so.id::text as special_offer_id,
        so.offer_class::text as offer_class,
        so.product_title,
        so.teacher_id::text as special_offer_teacher_id,
        so.lifecycle_status::text as lifecycle_status,
        so.sellable,
        so.price_amount_cents,
        so.price_currency,
        r.state_hash,
        so.product_tagline,
        r.product_description,
        r.package_description_generation_id,
        r.package_description_generated_text_hash,
        pdc.package_description_candidate_generation_id,
        pdc.package_description_candidate_moderation_event_id,
        pdc.package_description_candidate_generated_text_hash,
        pdc.package_description_candidate_moderation_status,
        pdc.package_description_candidate_audit_id,
        pdc.package_description_candidate_audit_action_id,
        pdc.package_description_candidate_audit_plan_digest,
        pdc.package_description_candidate_audit_idempotency_key_hash,
        coalesce(pdc.package_description_generation_complete, false)
            as package_description_generation_complete,
        psc.product_summary_generation_id,
        psc.product_summary_generated_text_hash,
        psc.product_summary_generated_text_length,
        psc.product_summary_audit_id,
        psc.product_summary_audit_action_id,
        psc.product_summary_audit_plan_digest,
        psc.product_summary_audit_idempotency_key_hash,
        coalesce(psc.product_summary_generation_complete, false)
            as product_summary_generation_complete,
        r.checkout_ready,
        r.product_title_ready,
        r.product_description_ready,
        r.image_current,
        kg.key_art_generation_id,
        kg.key_art_source_media_asset_id,
        kg.key_art_moderation_event_id,
        kg.key_art_moderation_status,
        kg.key_art_generation_audit_id,
        kg.key_art_generation_audit_action_id,
        kg.key_art_generation_audit_plan_digest,
        kg.key_art_generation_audit_idempotency_key_hash,
        coalesce(kg.key_art_generation_complete, false)
            as key_art_generation_complete,
        r.active_source_art_generation_id::text as key_art_current_generation_id,
        cb.source_media_asset_id::text as key_art_current_source_media_asset_id,
        cb.binding_event_sequence as key_art_current_binding_event_sequence,
        cb.moderation_status as key_art_current_moderation_status,
        r.active_output_id::text as composite_output_id,
        r.active_media_asset_id::text as composite_media_asset_id,
        o.source_art_generation_id::text as composite_source_art_generation_id,
        o.state_hash as composite_state_hash,
        -- ITO-1: since V2_0159 the readiness surface decides checkout on the
        -- commerce-terms stamp, not on the state hash alone. An offer prepared
        -- before that slot carries prepared_state_hash = state_hash and still
        -- fails checkout; if the inventory kept calling it current, the plan
        -- could never offer the PREPARE that repairs it. So the surface's own
        -- commerce_mapping_current is part of the word "current" here.
        (
            r.prepared_state_hash is not null
            and r.prepared_state_hash = r.state_hash
            and r.prepared_at is not null
            and coalesce(r.commerce_mapping_current, false)
        ) as prepared_current,
        r.stripe_product_id,
        r.active_stripe_price_id,
        exists (
            select 1
            from app.special_offer_stripe_price_mappings as mapping
            where mapping.special_offer_id = so.id
              and mapping.stripe_product_id = r.stripe_product_id
              and mapping.price_amount_cents = r.price_amount_cents
              and mapping.price_currency = r.price_currency
              and mapping.state_hash = r.state_hash
        ) as provider_price_mapping_exists,
        soc.course_id::text as package_course_id,
        soc.position as package_position,
        c.title as package_course_title,
        c.course_group_id::text as package_course_group_id,
        c.required_enrollment_source::text as package_required_enrollment_source
    from app.special_offers as so
    left join app.special_offer_prepare_readiness_surface as r
      on r.special_offer_id = so.id
    left join app.special_offer_key_art_current_binding as cb
      on cb.special_offer_id = so.id
    left join app.special_offer_composite_image_outputs as o
      on o.id = r.active_output_id
    left join latest_package_description_candidate as pdc
      on pdc.special_offer_id = so.id
    left join latest_governed_key_art_generation as kg
      on kg.special_offer_id = so.id
    left join latest_product_summary_candidate as psc
      on psc.special_offer_id = so.id::text
    left join app.special_offer_courses as soc
      on soc.special_offer_id = so.id
    left join app.courses as c
      on c.id = soc.course_id
    order by
        so.id asc,
        soc.position asc nulls last,
        soc.course_id asc nulls last
"""

_FAMILY_BINDING_QUERY = """
    select
        pofb.id::text as binding_id,
        pofb.course_group_id::text as course_group_id,
        pofb.special_offer_id::text as special_offer_id,
        pofb.package_id::text as package_id,
        pofb.campaign_id,
        pofb.binding_state::text as binding_state,
        pofb.rollout_state::text as rollout_state
    from app.premium_offer_family_bindings as pofb
    order by
        pofb.course_group_id asc,
        pofb.updated_at desc,
        pofb.id asc
"""

_CLONE_LINEAGE_QUERY = """
    select
        info ->> 'course_group_id' as course_group_id,
        info ->> 'source_archived_special_offer_id' as source_archived_special_offer_id,
        info ->> 'cloned_special_offer_id' as cloned_special_offer_id,
        info ->> 'plan_digest' as plan_digest,
        info ->> 'action_id' as action_id,
        info ->> 'idempotency_key_hash' as idempotency_key_hash,
        info ->> 'result' as result
    from app.billing_logs
    where step = 'canonical_family_offer_clone_special_offer'
      and info ->> 'result' in ('created', 'already_exists')
      and nullif(info ->> 'course_group_id', '') is not null
      and nullif(info ->> 'source_archived_special_offer_id', '') is not null
      and nullif(info ->> 'cloned_special_offer_id', '') is not null
      and nullif(info ->> 'plan_digest', '') is not null
      and nullif(info ->> 'action_id', '') is not null
      and nullif(info ->> 'idempotency_key_hash', '') is not null
    order by
        info ->> 'course_group_id',
        info ->> 'source_archived_special_offer_id',
        info ->> 'cloned_special_offer_id',
        created_at asc,
        id asc
"""


__all__ = [
    "build_canonical_family_offer_commerce_inventory",
    "build_canonical_family_offer_commerce_inventory_from_rows",
]
