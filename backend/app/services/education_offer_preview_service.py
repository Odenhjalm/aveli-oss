"""Read-only teacher preview using the same price and terms renderers as buyers."""
import hashlib
from psycopg.rows import dict_row
from .special_offer_price_comparison_service import offer_price_facts
from .special_offer_readiness_projection_service import education_offer_facts
from .special_offer_commerce_terms_service import canonical_json_bytes
from .special_offers_service import SpecialOfferDomainError


def preview_terms(education_duration_months):
    """The terms a saved offer with this duration gets: same months of membership, or legacy."""
    if education_duration_months is None:
        return {'terms_version': None, 'education_duration_months': None, 'included_membership_months': None}
    return {'terms_version': 'education_package_v3', 'education_duration_months': education_duration_months,
            'included_membership_months': education_duration_months}


def preview_payload(*, ids, courses, price_amount_cents, education_duration_months):
    """Pure part of the preview: the buyer's price-facts texts for the selected courses."""
    terms = preview_terms(education_duration_months)
    facts = education_offer_facts(terms)
    price = offer_price_facts(offer_amount=price_amount_cents, currency='sek', courses=courses, terms=terms)
    # The hash covers what the teacher is shown, including the membership
    # valuation, so a changed valuation is a different preview.
    evidence = {'course_ids': ids, 'course_prices': courses, 'price_amount_cents': price_amount_cents, 'facts': facts,
                'price_text': price.price_text, 'comparison_text': price.comparison_text,
                'membership_amount_cents': price.membership_amount_cents}
    return {'preview_hash': hashlib.sha256(canonical_json_bytes(evidence)).hexdigest(),
            'facts': facts, 'price_text': price.price_text, 'comparison_text': price.comparison_text}


async def preview(db,*,teacher_id,course_ids,price_amount_cents,education_duration_months):
    ids=[str(cid) for cid in course_ids]
    if not 1<=len(ids)<=5 or len(set(ids))!=len(ids):
        raise SpecialOfferDomainError('invalid_course_selection',status_code=422)
    async with db.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT id::text AS course_id,price_amount_cents,price_currency FROM app.courses WHERE teacher_id=%s AND id=ANY(%s::uuid[])',
                (teacher_id,ids))
            rows=[dict(row) for row in await cur.fetchall()]
    if len(rows)!=len(ids):raise SpecialOfferDomainError('course_not_owned',status_code=403)
    by_id={row['course_id']:row for row in rows};courses=[by_id[cid] for cid in ids]
    return preview_payload(ids=ids,courses=courses,price_amount_cents=price_amount_cents,
                           education_duration_months=education_duration_months)
