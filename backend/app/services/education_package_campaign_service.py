"""Current v3 campaign facts and preview guard, without sending email."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from psycopg.rows import dict_row

from .education_campaign_letter_claims import CampaignCopyConflict, letter_issues
from .education_package_copy_service import copy_facts, correct_source_language
from .special_offer_price_comparison_service import OfferPriceFacts, campaign_fields_with_current_prices, offer_price_facts


async def _read_snapshot(cur: Any, special_offer_id: str) -> dict[str, Any] | None:
    # One statement observes the offer, published image and course prices
    # together. The public-destination preflight already locks the offer.
    await cur.execute("""
        select o.terms_version, o.education_duration_months, o.included_membership_months,
               o.price_amount_cents, o.price_currency, r.commerce_terms_hash,
               r.image_current, output.created_at as image_changed_at,
               prices.courses
          from app.special_offers o
          join app.special_offer_prepare_readiness_surface r on r.special_offer_id=o.id
          left join app.special_offer_composite_image_outputs output on output.special_offer_id=o.id
          left join lateral (
            select jsonb_agg(jsonb_build_object('course_id',c.id::text,
                     'price_amount_cents',c.price_amount_cents,'price_currency',c.price_currency)
                     order by oc.position) as courses
              from app.special_offer_courses oc join app.courses c on c.id=oc.course_id
             where oc.special_offer_id=o.id
          ) prices on true
         where o.id=%s::uuid
    """, (special_offer_id,))
    return await cur.fetchone()


async def current_snapshot(cur: Any, row: Mapping[str, Any]) -> dict[str, Any]:
    snapshot = await _read_snapshot(cur, str(row["special_offer_id"]))
    if not snapshot or snapshot['image_current'] is not True or snapshot['image_changed_at'] is None:
        raise ValueError('education_campaign_commercial_facts_stale')
    for field in ('terms_version','education_duration_months','included_membership_months',
                  'price_amount_cents','price_currency','commerce_terms_hash'):
        if snapshot[field] != row.get(field):
            raise ValueError('education_campaign_commercial_facts_stale')
    return dict(snapshot)


async def require_current_preview(cur: Any, row: Mapping[str, Any], snapshot: Mapping[str, Any]) -> None:
    from ..repositories import teacher_offer_campaign_occurrence_contents as content_repo
    from .teacher_offer_campaign_content_service import has_current_occurrence_preview
    from .teacher_offer_campaign_service import legacy_preview_is_current
    if row.get('content_source_kind') == 'occurrence':
        conn = getattr(cur, 'connection', None) or cur
        contents = await content_repo.list_contents(conn,campaign_id=str(row['campaign_id']))
        valid = has_current_occurrence_preview(contents,offer_image_changed_at=snapshot['image_changed_at'])
    else:
        valid = legacy_preview_is_current(row,offer_image_changed_at=snapshot['image_changed_at'])
    if not valid:
        raise ValueError('education_campaign_preview_stale')


async def draft_snapshot(conn: Any, special_offer_id: str) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        snapshot = await _read_snapshot(cur, special_offer_id)
    return snapshot


def draft_issues(row: Mapping[str, Any], snapshot: Mapping[str, Any] | None) -> list[dict[str, str]]:
    if snapshot and snapshot["terms_version"] == "education_package_v3":
        try:
            render_fields(row, snapshot, authored=True)
        except CampaignCopyConflict as exc:
            return exc.issues
    return []


def render_fields(row: Mapping[str, Any], snapshot: Mapping[str, Any], *, authored: bool = False) -> tuple[dict[str, Any], OfferPriceFacts]:
    facts = copy_facts(snapshot)
    if not facts:
        raise ValueError('education_campaign_terms_invalid')
    comparison = offer_price_facts(offer_amount=snapshot['price_amount_cents'],currency=snapshot['price_currency'],
                                   courses=snapshot.get('courses') or [],terms=snapshot)
    if authored:
        issues = letter_issues(row, facts, comparison)
        if issues:
            raise CampaignCopyConflict(issues)
    # Use the same composition for a teacher preview and its eventual delivery.
    # Older frozen mail can contain monetary claims replaced by the established
    # renderer; validate its final output, without modifying any stored letter.
    fields = campaign_fields_with_current_prices(row, claim_facts=None)
    fields = {key: correct_source_language(value) for key, value in fields.items()}
    remaining = letter_issues(fields, facts, comparison)
    if remaining:
        raise CampaignCopyConflict(remaining)
    binding = {**facts, 'price_amount_cents':snapshot['price_amount_cents'],
               'price_currency':snapshot['price_currency'],'commerce_terms_hash':snapshot['commerce_terms_hash'],
               'separate_amount_cents':comparison.separate_amount_cents,'saving_amount_cents':comparison.saving_amount_cents}
    # Campaign copy carries the two-sentence summary. Full payment terms
    # remain on the offer and in checkout.
    fields['education_text'] = facts['education_membership_text']
    fields['price_breakdown'] = ({'headline':comparison.price_text,
        'calculation':comparison.calculation_text,'saving':comparison.saving_text}
        if comparison.has_value_summary else None)
    fields['commercial_facts_hash'] = hashlib.sha256(json.dumps(binding,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {**row,**fields}, comparison


def membership_text(facts: Mapping[str, Any]) -> str:
    return '\n'.join((facts['education_membership_text'],
        'Utan ett löpande abonnemang: '+facts['new_member_text'],
        'För befintlig betalmedlem: '+facts['existing_member_text']))
