"""Versioned quote, immutable order terms and provider-independent Checkout input."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re
from typing import Any,Mapping
from uuid import UUID
from urllib.parse import urlsplit

from . import special_offer_purchase_quote_service as legacy_quotes
from .special_offer_commerce_terms_service import canonical_json_bytes, education_commerce_terms
from .education_membership_terms import education_months
from .special_offer_checkout_service import SpecialOfferCheckoutError
from ..schemas.special_offer_purchase_quote import EducationPackageQuoteV3

AUTHORITY='EDUCATION-PACKAGE-V3-2026-10-25-v1'
QUOTE_HASH_FIELDS=('terms_version','commerce_terms_hash','user_id','ordered_course_ids','remaining_course_ids',
    'owned_course_credits','billing_relation_id','billing_desired_version','currency','package_amount_cents','deduction_amount_cents',
    'small_balance_credit_amount_cents','payable_amount_cents','education_duration_months','included_membership_months')
ERROR_MESSAGES={
    'package_membership_terms_required':'Erbjudandets medlemsvillkor uppdateras. Försök igen när erbjudandet är klart.',
    "education_sales_paused":"Köp av utbildningspaket är tillfälligt stängda. Ditt tidigare köp och din medlemstid finns kvar.",
    'offer_terms_changed':'Erbjudandet har ändrats. Kontrollera de nya villkoren innan du fortsätter.',
    'all_courses_owned':'Du äger redan alla kurser i paketet.',
    'billing_relation_conflict':'Vi behöver kontrollera ditt befintliga medlemskap innan ett nytt köp kan fortsätta.',
    'billing_identity_unresolved':'Vi behöver kontrollera kopplingen till ditt betalmedlemskap.',
    'checkout_identity_unresolved':'Kontokopplingen för det här köpförsöket behöver kontrolleras. Kontakta support.',
    'provider_outcome_unknown':'Vi kontrollerar betalningsläget. Starta inte ett nytt köp under tiden.',
    'native_purchase_not_eligible':'Köp är inte tillgängligt i den här appversionen.',
}

class EducationPurchaseError(SpecialOfferCheckoutError):
    def __init__(self,code,status_code=409):
        super().__init__(code,status_code=status_code)
        self.message=ERROR_MESSAGES[code]
        self.recovery_action=None


class EducationPurchaseRecovery(EducationPurchaseError):
    """Server-only handoff to an already owned, overlapping purchase."""
    def __init__(self,order_id):
        super().__init__('provider_outcome_unknown')
        self.order_id=str(order_id)

def quote_digest(quote):
    return hashlib.sha256(canonical_json_bytes({k:quote[k] for k in QUOTE_HASH_FIELDS})).hexdigest()

def matches_seen_quote(quote,seen_quote_id):
    # A visitor's quote has no account, so its id never equals the buyer's own. With the
    # account taken out the two agree exactly when the economics, terms and billing are
    # unchanged; any other difference still needs the buyer's acceptance.
    return seen_quote_id in (quote['quote_id'],quote_digest({**quote,'user_id':None}))


def same_purchase_quote(left, right):
    if not isinstance(left,Mapping) or not isinstance(right,Mapping):return False
    validate_education_quote(left)
    validate_education_quote(right)
    return all(left[key]==right[key] for key in QUOTE_HASH_FIELDS
        if key not in ('billing_relation_id','billing_desired_version'))

def build_education_quote(*, legacy_quote: dict,commerce_terms: dict,billing_relation_id: str|None=None,
                          billing_desired_version: int=0) -> dict:
    legacy_quotes.validate_purchase_quote(legacy_quote)
    if commerce_terms['terms_version']!='education_package_v3': raise ValueError('Unsupported terms version')
    months=education_months(commerce_terms['education_duration_months'])
    if commerce_terms['included_membership_months']!=months: raise ValueError('membership_terms_invalid')
    if legacy_quote['special_offer_id']!=commerce_terms['special_offer_id'] or legacy_quote['ordered_course_ids']!=commerce_terms['ordered_course_ids'] or legacy_quote['package_amount_cents']!=commerce_terms['price_amount_cents'] or legacy_quote['currency']!=commerce_terms['currency']:
        raise ValueError('Quote does not match commerce terms')
    if type(billing_desired_version) is not int or billing_desired_version<0: raise ValueError('Invalid billing version')
    if billing_relation_id is not None: billing_relation_id=str(UUID(str(billing_relation_id)))
    elif billing_desired_version: raise ValueError('Version requires billing relation')
    quote={key:deepcopy(legacy_quote[key]) for key in ('currency','package_amount_cents','deduction_amount_cents','small_balance_credit_amount_cents','payable_amount_cents',
        'owned_course_count','all_courses_owned','ordered_course_ids','owned_courses','payment_evidence','formatted_package_price','formatted_deduction','formatted_small_balance_credit','formatted_payable_price')}
    owned={row['course_id'] for row in quote['owned_courses']}
    evidence={row['course_id']:row for row in quote['payment_evidence']}
    credits=[]
    for row in quote['owned_courses']:
        source=evidence.get(row['course_id'])
        if source and row['deduction_amount_cents']>0:
            credits.append({'course_id':row['course_id'],'economic_payment_key':':'.join((source['provider'],source['provider_environment'],source['provider_reference'])),
                            'credit_amount_cents':row['deduction_amount_cents']})
    quote.update(terms_version='education_package_v3',commerce_terms_hash=hashlib.sha256(canonical_json_bytes(commerce_terms)).hexdigest(),
        user_id=legacy_quote['buyer_user_id'],special_offer_id=commerce_terms['special_offer_id'],
        remaining_course_ids=[c for c in quote['ordered_course_ids'] if c not in owned],owned_course_credits=credits,
        billing_relation_id=billing_relation_id,billing_desired_version=billing_desired_version,education_duration_months=months,included_membership_months=months,
        calendar_policy='utc_clamp_v1',membership_extension_policy='append_paid_coverage_v1',course_access_policy='retained_purchase_access_v1')
    quote['quote_id']=quote_digest(quote)
    validate_education_quote(quote)
    return quote

def validate_education_quote(quote: Mapping[str,Any]) -> None:
    if quote.get('terms_version')!='education_package_v3' or quote.get('quote_id')!=quote_digest(quote): raise ValueError('Invalid frozen education quote')
    education_months(quote['education_duration_months'])
    if quote['included_membership_months']!=quote['education_duration_months']: raise ValueError('membership_terms_invalid')
    ordered=quote['ordered_course_ids'];remaining=quote['remaining_course_ids'];owned=quote['owned_courses']
    owned_ids=[r['course_id'] for r in owned]
    if (not ordered or len(ordered)!=len(set(ordered)) or len(owned_ids)!=len(set(owned_ids))
        or not set(owned_ids)<=set(ordered) or quote['owned_course_count']!=len(owned_ids)
        or remaining!=[c for c in ordered if c not in set(owned_ids)]): raise ValueError('Invalid course partition')
    for value in [*ordered,quote['special_offer_id']]+([quote['user_id']] if quote['user_id'] else []):
        if str(UUID(value))!=value: raise ValueError('Noncanonical identity')
    if not re.fullmatch('[0-9a-f]{64}',quote['commerce_terms_hash']): raise ValueError('Invalid commerce hash')
    relation=quote['billing_relation_id'];version=quote['billing_desired_version']
    if type(version) is not int or version<0 or (relation is None and version!=0): raise ValueError('Invalid billing version')
    if relation is not None and str(UUID(relation))!=relation: raise ValueError('Invalid billing relation')
    if type(quote['all_courses_owned']) is not bool or quote['all_courses_owned']!=(not remaining): raise ValueError('Invalid all-owned status')
    for key in ('package_amount_cents','deduction_amount_cents','small_balance_credit_amount_cents','payable_amount_cents'):
        if type(quote[key]) is not int or quote[key]<0: raise ValueError('Invalid amount')
    total=quote['package_amount_cents'];deduction=quote['deduction_amount_cents'];waiver=quote['small_balance_credit_amount_cents'];due=quote['payable_amount_cents']
    if total!=deduction+waiver+due or waiver!=(total-deduction if 0<total-deduction<300 else 0): raise ValueError('Invalid amount allocation')
    credits=quote['owned_course_credits']
    credit_ids=[c['course_id'] for c in credits]
    if credit_ids!=[c for c in ordered if c in set(credit_ids)] or not set(credit_ids)<=set(owned_ids): raise ValueError('Invalid credit order')
    if any(type(c['credit_amount_cents']) is not int or c['credit_amount_cents']<=0
           or not re.fullmatch(r'stripe:(test|live):[^:]+',c['economic_payment_key']) for c in credits): raise ValueError('Invalid payment evidence')
    if sum(c['credit_amount_cents'] for c in credits)!=deduction: raise ValueError('Credit evidence does not cover deduction')
    if quote['currency']!='sek': raise ValueError('Unsupported education currency')
    EducationPackageQuoteV3.model_validate(public_education_quote(quote))

def public_education_quote(quote: Mapping[str,Any]) -> dict:
    result={key:deepcopy(quote[key]) for key in EducationPackageQuoteV3.model_fields}
    result['owned_courses']=legacy_quotes.public_price_quote(dict(quote))['owned_courses']
    return result

def build_frozen_terms(*, quote: dict,commerce_terms: dict,authorized_acquisition_context: Mapping[str,Any],
                       buyer_class: str,provider_environment: str) -> dict:
    validate_education_quote(quote)
    if quote['all_courses_owned']: raise EducationPurchaseError('all_courses_owned')
    if quote['user_id'] is None: raise ValueError('Authenticated user required')
    if provider_environment not in ('test','live'): raise ValueError('Unknown provider environment')
    if buyer_class not in ('NEW_MEMBER','FREE_NYFIKEN','CURRENT_MEMBER','CURRENT_PAID','CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE','MEMBERSHIP_REVIEW'):
        raise EducationPurchaseError('billing_identity_unresolved')
    if hashlib.sha256(canonical_json_bytes(commerce_terms)).hexdigest()!=quote['commerce_terms_hash']: raise EducationPurchaseError('offer_terms_changed')
    allowed={'checkout_type','membership_flow','product_key','user_id','special_offer_id','offer_id','package_id','teacher_id','price_id','state_hash',
        'snapshot_signature','stripe_mode','acquisition_intent_id','campaign_id','referrer_user_id','originating_path','destination_path','source_authority',
        'eligibility_id','course_group_id','premium_offer_family_binding_id','membership_source','membership_grant_source','checkout_flow','provider','provider_environment'}
    from .intro_completion_special_offer_checkout_eligibility import _PAYMENT_METADATA_KEYS
    allowed.update(_PAYMENT_METADATA_KEYS)
    allowed.update(('prepared_state_hash','course_count','idempotency_key_authority'))
    context={key:value for key,value in authorized_acquisition_context.items() if key in allowed}
    if context.get('user_id')!=quote['user_id'] or context.get('special_offer_id')!=quote['special_offer_id'] or not context.get('acquisition_intent_id'):
        raise ValueError('Acquisition authority does not match quote')
    membership=min(13000,quote['payable_amount_cents']);content=quote['payable_amount_cents']-membership
    share,remainder=divmod(content,len(quote['remaining_course_ids']))
    allocations=[{'course_id':cid,'currency':'sek','paid_amount_cents':share+(i<remainder)} for i,cid in enumerate(quote['remaining_course_ids'])]
    return dict(schema_version='education_frozen_terms_v1',authority_id=AUTHORITY,
        **{k:commerce_terms[k] for k in ('offer_class','teacher_id','course_group_id','generation_ordinal','ordered_course_ids')},
        remaining_course_ids=deepcopy(quote['remaining_course_ids']),owned_course_credits=deepcopy(quote['owned_course_credits']),course_payment_allocations=allocations,
        authorized_acquisition_context=context,buyer_class=buyer_class,provider_environment=provider_environment,accepted_quote=deepcopy(quote),
        billing_relation_id=quote['billing_relation_id'],billing_desired_version=quote['billing_desired_version'])

def checkout_parameters(*, order: Mapping[str,Any],frozen_terms: Mapping[str,Any],customer_id: str,attempt_id: str,
                        integration_identifier: str,success_url: str,cancel_url: str,title: str) -> dict:
    validate_frozen_terms(frozen_terms)
    quote=frozen_terms['accepted_quote']
    if str(order['user_id'])!=quote['user_id'] or str(order['special_offer_id'])!=quote['special_offer_id'] or order['amount_cents']!=quote['payable_amount_cents'] or order['currency']!=quote['currency']:
        raise ValueError('Order/Checkout mismatch')
    if not re.fullmatch(r'aveli_education_v3_[a-z]{8}',integration_identifier): raise ValueError('Invalid integration identifier')
    for url in (success_url,cancel_url):
        parts=urlsplit(url)
        if parts.scheme!='https' or not parts.netloc or parts.username or parts.password: raise ValueError('Server-owned HTTPS return URL required')
    return {'mode':'payment','ui_mode':'hosted_page','customer':customer_id,'locale':'sv',
        'integration_identifier':integration_identifier,'client_reference_id':str(order['id']),
        'success_url':success_url,'cancel_url':cancel_url,
        'metadata':{'order_id':str(order['id']),'checkout_attempt_id':attempt_id,'user_id':quote['user_id'],'terms_version':'education_package_v3'},
        'payment_intent_data':{'metadata':{'order_id':str(order['id']),'checkout_attempt_id':attempt_id,'user_id':quote['user_id'],'terms_version':'education_package_v3'}},
        'line_items':[{'quantity':1,'price_data':{'currency':'sek','unit_amount':quote['payable_amount_cents'],
            'product_data':{'name':title or 'Utbildningspaket','description':f"{quote['education_duration_months']} månaders utbildning med medlemskap. Engångsköp."}}}]}


def validate_frozen_terms(frozen_terms: Mapping[str,Any]) -> None:
    quote=frozen_terms['accepted_quote']
    commerce=education_commerce_terms(special_offer_id=quote['special_offer_id'],teacher_id=frozen_terms['teacher_id'],
        price_amount_cents=quote['package_amount_cents'],price_currency=quote['currency'],
        ordered_course_ids=frozen_terms['ordered_course_ids'],education_duration_months=quote['education_duration_months'],
        included_membership_months=quote['included_membership_months'],offer_class=frozen_terms['offer_class'],
        course_group_id=frozen_terms['course_group_id'],generation_ordinal=frozen_terms['generation_ordinal'])
    expected=build_frozen_terms(quote=dict(quote),commerce_terms=commerce,
        authorized_acquisition_context=frozen_terms['authorized_acquisition_context'],buyer_class=frozen_terms['buyer_class'],
        provider_environment=frozen_terms['provider_environment'])
    if canonical_json_bytes(expected)!=canonical_json_bytes(dict(frozen_terms)):
        raise ValueError('Frozen education authority mismatch')
