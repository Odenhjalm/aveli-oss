from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence
from uuid import UUID


COMMERCE_TERMS_VERSION = "special_offer_commerce_terms_v1"

def canonical_json_bytes(value: Any) -> bytes:
    def validate(item):
        if item is None or type(item) in (str,int,bool): return
        if isinstance(item,list):
            for child in item: validate(child)
            return
        if isinstance(item,dict) and all(type(key) is str for key in item):
            for child in item.values(): validate(child)
            return
        raise ValueError('Canonical JSON admits only objects, arrays, strings, integers, booleans and null')
    validate(value)
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')

def education_commerce_terms(*, special_offer_id: Any,teacher_id: Any,price_amount_cents: Any,
                             price_currency: Any,ordered_course_ids: Sequence[Any],education_duration_months: Any,
                             included_membership_months: Any,offer_class: str='teacher_authored',
                             course_group_id: Any=None,generation_ordinal: Any=None) -> dict[str,Any]:
    from .education_membership_terms import education_months
    months=education_months(education_duration_months)
    if type(included_membership_months) is not int or included_membership_months!=months:
        raise ValueError('membership_terms_invalid')
    courses=[_uuid_text(course) for course in ordered_course_ids]
    if not courses or len(set(courses))!=len(courses): raise ValueError('Invalid ordered course set')
    if type(price_amount_cents) is not int or price_amount_cents<=0 or _currency(price_currency)!='sek': raise ValueError('Invalid education package price')
    if offer_class=='teacher_authored':
        if course_group_id is not None or generation_ordinal is not None: raise ValueError('Teacher offer cannot carry intro identity')
    elif offer_class=='intro_transition':
        if course_group_id is None or type(generation_ordinal) is not int or generation_ordinal<1: raise ValueError('Missing intro identity')
    else: raise ValueError('Invalid offer class')
    return dict(terms_version='education_package_v3',special_offer_id=_uuid_text(special_offer_id),teacher_id=_uuid_text(teacher_id),
                offer_class=offer_class,course_group_id=_uuid_text(course_group_id) if course_group_id else None,generation_ordinal=generation_ordinal,
                ordered_course_ids=courses,price_amount_cents=price_amount_cents,currency='sek',education_duration_months=months,
                included_membership_months=months,calendar_policy='utc_clamp_v1',membership_extension_policy='append_paid_coverage_v1',
                course_access_policy='retained_purchase_access_v1')


def compute_special_offer_commerce_terms_hash(
    *,
    special_offer_id: Any,
    teacher_id: Any,
    price_amount_cents: Any,
    price_currency: Any,
    ordered_course_ids: Sequence[Any],
    selected_image_id: Any = None,
    product_description: Any = None,
    product_title: Any = None,
    product_tagline: Any = None,
    generation_provenance: Any = None,
    terms_version: str | None = None,
    education_duration_months: int | None = None,
    included_membership_months: int | None = None,
    offer_class: str = 'teacher_authored',
    course_group_id: Any = None,
    generation_ordinal: int | None = None,
) -> str:
    """Hash only the purchase, Stripe and fulfillment terms.

    The named discarded arguments make the excluded content surfaces explicit
    at call sites and in regression tests.  Stripe's product name is fixed and
    its purchase metadata contains offer/teacher identity, not teacher copy.
    """

    del (
        selected_image_id,
        product_description,
        product_title,
        product_tagline,
        generation_provenance,
    )
    if terms_version is not None:
        if terms_version!='education_package_v3': raise ValueError('Unsupported education terms version')
        value=education_commerce_terms(special_offer_id=special_offer_id,teacher_id=teacher_id,price_amount_cents=price_amount_cents,
            price_currency=price_currency,ordered_course_ids=ordered_course_ids,education_duration_months=education_duration_months,
            included_membership_months=included_membership_months,offer_class=offer_class,course_group_id=course_group_id,generation_ordinal=generation_ordinal)
        return hashlib.sha256(canonical_json_bytes(value)).hexdigest()
    if education_duration_months is not None or included_membership_months is not None:
        raise ValueError('membership_terms_invalid')
    payload = [
        COMMERCE_TERMS_VERSION,
        _uuid_text(special_offer_id),
        _uuid_text(teacher_id),
        _positive_int(price_amount_cents),
        _currency(price_currency),
        [_uuid_text(course_id) for course_id in ordered_course_ids],
    ]
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(", ", ": "),
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def commerce_mapping_is_current(
    facts: Mapping[str, Any] | None,
    *,
    current_commerce_terms_hash: str,
) -> bool:
    if facts is None:
        return False
    current_hash = _hash_or_none(current_commerce_terms_hash)
    prepared_hash = _hash_or_none(facts.get("prepared_commerce_terms_hash"))
    mapping_hash = _hash_or_none(facts.get("commerce_terms_hash"))
    return (
        current_hash is not None
        and prepared_hash == current_hash
        and mapping_hash == current_hash
        and facts.get("commerce_prepared_at") is not None
        and bool(str(facts.get("stripe_product_id") or "").strip())
        and bool(str(facts.get("active_stripe_price_id") or "").strip())
        and bool(facts.get("active_price_mapping_id"))
    )


async def compute_current_commerce_terms_hash(
    conn: Any,
    *,
    special_offer_id: Any,
    teacher_id: Any,
    price_amount_cents: Any,
    price_currency: Any,
) -> str:
    query = """
        select app.compute_special_offer_commerce_terms_hash(
          %s::uuid,
          %s::uuid,
          %s,
          %s
        ) as commerce_terms_hash
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                _uuid_text(special_offer_id),
                _uuid_text(teacher_id),
                _positive_int(price_amount_cents),
                _currency(price_currency),
            ),
        )
        row = await cur.fetchone()
    value = row[0] if row and not isinstance(row, Mapping) else (
        row.get("commerce_terms_hash") if row else None
    )
    normalized = _hash_or_none(value)
    if normalized is None:
        raise ValueError("current commerce terms hash unavailable")
    return normalized


def _uuid_text(value: Any) -> str:
    return str(UUID(str(value).strip()))


def _positive_int(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("positive integer required")
    parsed = int(value)
    if parsed <= 0:
        raise ValueError("positive integer required")
    return parsed


def _currency(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if len(normalized) != 3 or not normalized.isalpha():
        raise ValueError("three-letter currency required")
    return normalized


def _hash_or_none(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    if len(normalized) != 64 or any(char not in "0123456789abcdef" for char in normalized):
        return None
    return normalized


__all__ = [
    "COMMERCE_TERMS_VERSION",
    "commerce_mapping_is_current",
    "compute_current_commerce_terms_hash",
    "compute_special_offer_commerce_terms_hash",
]
