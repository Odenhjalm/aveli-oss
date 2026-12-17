"""Provider proof and immutable plans for education membership deferral."""
from datetime import datetime,timedelta,timezone
import hashlib
import math
from .education_stripe_client import invoice_subscription,reference,subscription_period
from .special_offer_commerce_terms_service import canonical_json_bytes


class BillingReview(ValueError):
    """Safe reason code; never expose the provider's raw error or customer data."""


def digest(value): return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def timestamp(value):
    if type(value) is not int or value<=0: raise BillingReview('billing_timestamp_unknown')
    return datetime.fromtimestamp(value,timezone.utc)


def subscription_identity(sub,relation):
    if (sub.get('object')!='subscription' or sub.get('id')!=relation['provider_subscription_id']
        or reference(sub.get('customer'))!=relation['provider_customer_id']
        or type(sub.get('livemode')) is not bool or sub['livemode']!=(relation['environment']=='live')
        or relation['provider']!='stripe'):
        raise BillingReview('billing_identity_mismatch')
    if sub.get('status') not in ('active','trialing','past_due','paused','canceled','incomplete_expired'):
        raise BillingReview('billing_status_unknown')
    if any(sub.get(k) for k in ('schedule','pending_update','discount','discounts')):
        raise BillingReview('billing_configuration_unsupported')
    items=sub.get('items') or {};data=items.get('data') or []
    if items.get('has_more') or len(data)!=1: raise BillingReview('billing_items_ambiguous')
    item=data[0];price=item.get('price') or {};recurring=price.get('recurring') or {}
    if (not item.get('id') or not price.get('id') or price.get('currency')!='sek'
        or price.get('type')!='recurring' or recurring.get('usage_type')!='licensed'
        or recurring.get('interval') not in ('month','year') or recurring.get('interval_count')!=1
        or item.get('quantity')!=1 or item.get('discounts') or item.get('billing_thresholds')
        or sub.get('collection_method')!='charge_automatically'):
        raise BillingReview('billing_price_unsupported')
    start,end=subscription_period(sub);timestamp(start);timestamp(end)
    if end<=start: raise BillingReview('billing_period_invalid')
    return {'subscription_id':sub['id'],'customer_id':reference(sub['customer']),
        'environment':relation['environment'],'item_id':item['id'],'price_id':price['id'],
        'currency':'sek','interval':recurring['interval'],'interval_count':1,'quantity':1}


def cancellation(sub):
    return bool(sub.get('cancel_at_period_end') or sub.get('cancel_at') or sub.get('canceled_at')
                or sub.get('status') in ('canceled','incomplete_expired'))


def verified_paid_lines(snapshot,relation):
    """Positive settled recurring lines only; no trial dates, voids or estimates."""
    identity=subscription_identity(snapshot['subscription'],relation);result=[];seen=set()
    for invoice in snapshot['invoices']:
        if (reference(invoice.get('customer'))!=identity['customer_id']
            or invoice_subscription(invoice)!=identity['subscription_id']
            or type(invoice.get('livemode')) is not bool or invoice['livemode']!=(relation['environment']=='live')):
            raise BillingReview('billing_invoice_identity_mismatch')
        if invoice.get('status')!='paid' or not invoice.get('amount_paid'): continue
        if (type(invoice.get('amount_paid')) is not int or invoice['amount_paid']<0 or invoice.get('currency')!='sek'
            or invoice.get('amount_remaining')!=0 or not invoice.get('id')):
            raise BillingReview('billing_invoice_payment_ambiguous')
        lines=invoice.get('lines') or {}
        if lines.get('has_more'): raise BillingReview('billing_invoice_lines_incomplete')
        # Mixed invoices, prorations, credits and discounts need economic
        # reconciliation. They cannot silently be called a full paid period.
        data=lines.get('data') or []
        if len(data)!=1: raise BillingReview('billing_invoice_allocation_ambiguous')
        line=data[0];parent=line.get('parent') or {};details=parent.get('subscription_item_details') or {}
        pricing=line.get('pricing') or {};price_id=reference((pricing.get('price_details') or {}).get('price')) or reference(line.get('price'))
        item_id=reference(details.get('subscription_item')) or reference(line.get('subscription_item'))
        if (not item_id or not price_id
            or reference(details.get('subscription',line.get('subscription'))) not in (None,identity['subscription_id'])
            or line.get('proration') or details.get('proration') or line.get('discount_amounts')
            or type(line.get('amount')) is not int or line['amount']<=0 or line['amount']!=invoice['amount_paid']
            or line.get('currency')!='sek' or not line.get('id')):
            raise BillingReview('billing_invoice_allocation_ambiguous')
        period=line.get('period') or {};start=timestamp(period.get('start'));end=timestamp(period.get('end'))
        if end<=start: raise BillingReview('billing_invoice_period_invalid')
        key=(invoice['id'],line['id'])
        if key in seen: raise BillingReview('billing_invoice_duplicate_line')
        seen.add(key)
        proof={'invoice_id':invoice['id'],'invoice_line_id':line['id'],'subscription_id':identity['subscription_id'],
            'customer_id':identity['customer_id'],'environment':relation['environment'],'price_id':price_id,
            'period_start':period['start'],'period_end':period['end'],'amount_paid_cents':line['amount'],'currency':'sek'}
        result.append({'invoice_id':invoice['id'],'invoice_line_id':line['id'],'period_start':start,'period_end':end,
            'amount_paid_cents':line['amount'],'currency':'sek','evidence_digest':digest(proof)})
    return result


def debt_snapshot(invoices):
    return sorted([{'id':i['id'],'amount_remaining':i['amount_remaining'],'status':i['status']} for i in invoices
        if i.get('status') in ('open','uncollectible') and i.get('amount_remaining',0)>0],key=lambda i:i['id'])


def plan_operation(snapshot,relation,target_at,now):
    sub=snapshot['subscription'];identity=subscription_identity(sub,relation)
    if relation['cancel_intent'] or cancellation(sub): return None
    if sub['status']=='paused': raise BillingReview('billing_subscription_paused')
    if target_at<=now: raise BillingReview('billing_target_elapsed')
    pause=sub.get('pause_collection')
    if pause and (pause.get('behavior')!='void' or pause.get('resumes_at')):
        raise BillingReview('billing_pause_conflict')
    anchor=timestamp(sub.get('billing_cycle_anchor'))
    # The provider constrains an existing subscription relative to its own
    # anchor as well as current time. Unknown/old anchors use the protective
    # pause path; a conservative bound never shortens purchased entitlement.
    direct=(target_at<=now+timedelta(days=700) and target_at<=anchor+timedelta(days=730))
    baseline={k:sub.get(k) for k in ('trial_end','pause_collection','billing_cycle_anchor')}
    if pause:
        if target_at-now>timedelta(days=365):
            return {'kind':'set_void_pause','parameters':{'pause_collection':{'behavior':'void'}},'identity':identity,
                    'existing_debt':debt_snapshot(snapshot['invoices']),'provider_before':baseline}
        kind='atomic_resume_to_trial';parameters={'trial_end':math.ceil(target_at.timestamp()),'proration_behavior':'none','pause_collection':''}
    elif direct:
        kind='set_trial';parameters={'trial_end':math.ceil(target_at.timestamp()),'proration_behavior':'none'}
    else:
        kind='set_void_pause';parameters={'pause_collection':{'behavior':'void'}}
    return {'kind':kind,'parameters':parameters,'identity':identity,'existing_debt':debt_snapshot(snapshot['invoices']),'provider_before':baseline}


def readback_matches(payload,snapshot,relation):
    sub=snapshot['subscription'];identity=subscription_identity(sub,relation)
    if identity!=payload['identity']: raise BillingReview('billing_price_or_identity_changed')
    if cancellation(sub) or relation['cancel_intent']: return 'canceled'
    before={i['id']:i for i in payload['existing_debt']}
    after={i.get('id'):i for i in snapshot['invoices']}
    for invoice_id,debt in before.items():
        invoice=after.get(invoice_id)
        if invoice is None or invoice.get('status') not in ('paid',debt['status']):
            raise BillingReview('billing_old_debt_changed')
        if invoice.get('status')!='paid' and invoice.get('amount_remaining')!=debt['amount_remaining']:
            raise BillingReview('billing_old_debt_changed')
    pause=sub.get('pause_collection');kind=payload['operation_kind']
    if kind=='set_void_pause':
        return 'applied' if pause and pause.get('behavior')=='void' and not pause.get('resumes_at') else 'not_applied'
    if sub.get('trial_end')==payload['parameters']['trial_end'] and not pause and sub.get('status')=='trialing':
        return 'applied'
    return 'not_applied'
