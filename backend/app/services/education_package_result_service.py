"""Own-order read projection; payment readback is a separate authenticated POST."""
import asyncio
from datetime import datetime,timedelta,timezone
from ..utils.billing_dates import stockholm_date
from ..db import pool
from ..repositories import orders,payments,memberships,checkout_attempts
from . import education_package_purchase_service as purchase
from . import education_membership_access_service as access
from .education_membership_terms import MembershipGrant
from .education_package_checkout_service import resolve_frozen_checkout
from .education_membership_billing_worker import transaction
from psycopg.rows import dict_row
from .education_stripe_client import EducationStripeClient
from .special_offer_checkout_service import _require_stripe_context


async def view(order,*,conn):
    try:
        result=await _verified_view(order,conn=conn)
        result['display_dates']={k:stockholm_date(result.get(k)) for k in (
            'education_start','education_end','membership_credit_start','membership_credit_end','access_ends_at','next_billing_at')}
        return result
    except (ValueError,KeyError,TypeError):
        return {'order_id':str(order['id']),'special_offer_id':str(order['special_offer_id']),
            'terms_version':'education_package_v3','revision':1,'status':'blocked','payment_status':'unknown',
            'can_recheck':False,'reason_code':'evidence_unavailable','recovery_action':'contact_support',
            'message':'Köpets status kan inte verifieras säkert. Kontakta support.','price_quote':None,
            'education_start':None,'education_end':None,'membership_credit_end':None,
            'billing_status':'requires_review','billing_confirmed_at':None,'next_billing_at':None}


async def _verified_view(order,*,conn):
    terms=await orders.get_education_order_terms(order,conn=conn)
    user_id=str(order['user_id']);order_id=str(order['id'])
    attempt=await checkout_attempts.get_attempt_by_order_id(order_id,conn=conn)
    member=await memberships.get_membership(user_id,conn=conn)
    timeline=await access.timeline(conn,user_id,member or {})
    result={'order_id':order_id,'special_offer_id':str(order['special_offer_id']),
        'terms_version':'education_package_v3','revision':1,'status':'pending','payment_status':'pending',
        'can_recheck':True,'reason_code':None,'recovery_action':'check_payment_status',
        'education_start':None,'education_end':None,'membership_credit_end':None,
        'billing_status':'not_applicable','billing_confirmed_at':None,'next_billing_at':None,
        'message':'Vi väntar på bekräftad betalning för utbildningen.',
        'price_quote':purchase.public_education_quote(terms['frozen_terms']['accepted_quote'])}
    receipt=(order.get('metadata') or {}).get('education_fulfillment')
    if order['status']=='canceled':
        result.update(status='canceled',payment_status='not_paid',can_recheck=False,recovery_action='return_to_offer',
            message='Det här köpförsöket är avslutat. Du kan gå tillbaka till erbjudandet.')
        return result
    if receipt:
        payment=await payments.get_exact_special_offer_payment(order_id=order_id,reference=receipt['payment_reference'],
            amount_cents=order['amount_cents'],currency=order['currency'],environment=terms['frozen_terms']['provider_environment'],
            buyer_user_id=user_id,conn=conn)
        state=await access.projection(conn,user_id)
        grant=next((g for g in state['entries'] if isinstance(g,MembershipGrant) and g.id==receipt.get('credit_id') and g.order_id==order_id),None)
        if (order['status'] not in ('paid','refunded') or payment is None or str(payment['id'])!=receipt.get('payment_id')
            or receipt.get('user_id')!=user_id or receipt.get('order_id')!=order_id or grant is None
            or receipt.get('course_ids')!=terms['frozen_terms']['remaining_course_ids']):
            raise ValueError('Education result lacks exact atomic evidence')
        result.update(status='fulfilled',payment_status='settled',can_recheck=False,recovery_action='open_education',
            education_start=grant.training_start,education_end=grant.training_end,
            membership_credit_start=state['periods'][grant.id].start,
            membership_credit_end=state['periods'][grant.id].end,
            access_ends_at=timeline['access_ends_at'],
            billing_recovery_action=timeline.get('recovery_action'),
            **{k:timeline[k] for k in ('billing_status','billing_confirmed_at','next_billing_at','message')})
        if order['status']=='refunded':
            if not (order.get('metadata') or {}).get('education_refund'):raise ValueError('Education refund receipt missing')
            result.update(status='refunded',payment_status='refunded',recovery_action=None,
                education_start=None,education_end=None,membership_credit_start=None,membership_credit_end=None,next_billing_at=None,
                message='Köpet är återbetalat. Rättigheter från dina andra köp finns kvar.')
        else:
            from .special_offer_result_service import purchased_course_targets
            frozen = terms['frozen_terms']
            result['purchased_courses'] = await purchased_course_targets(
                order, frozen['authorized_acquisition_context'], conn=conn, teacher_id=frozen['teacher_id'],
                course_count=len(frozen['ordered_course_ids']),
                ordered_course_ids=frozen['ordered_course_ids'],
            )
        return result
    if (order['status']!='pending' or not attempt or (not attempt.get('stripe_checkout_id')
        and attempt['created_at']+timedelta(hours=23)<=datetime.now(timezone.utc))):
        result.update(status='blocked',payment_status='unknown',can_recheck=False,recovery_action='contact_support',
            reason_code='provider_outcome_unknown',message='Köpets betalningsläge behöver kontrolleras. Kontakta support innan du försöker igen.')
    return result


async def recheck(order_id,user_id,*,db_pool=pool,make_client=None):
    from .special_offer_result_service import _owned
    # Check ownership and active auth before constructing or calling a provider.
    from .education_package_checkout_service import load_owned
    await load_owned(db_pool,order_id,user_id)
    client=await asyncio.to_thread(make_client or (lambda:EducationStripeClient(_require_stripe_context())))
    checkout=None
    try:
        checkout=await resolve_frozen_checkout(db_pool,order_id=order_id,user_id=user_id,client=client)
    except purchase.EducationPurchaseError as exc:
        if exc.error_code not in ('provider_outcome_unknown','offer_terms_changed'):raise
    async with transaction(db_pool) as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT * FROM app.orders WHERE id=%s AND user_id=%s',(order_id,user_id))
            order=await cur.fetchone()
        _owned(order,user_id)
        result=await view(dict(order),conn=conn)
    if result['status']=='pending' and checkout and checkout.kind=='hosted':
        result.update(recovery_action='resume_checkout',checkout_url=checkout.checkout_url,
            message='Betalningen är inte klar. Du kan fortsätta i samma kassa.')
    return result
