"""V3 settlement: payment, course subset, credit and billing work commit together."""
from datetime import datetime,timezone
from typing import Mapping
import re

from psycopg.rows import dict_row
from ..db import pool
from ..repositories import orders,payments,memberships,membership_support,course_enrollments,checkout_attempts
from ..repositories import membership_billing_registry as registry
from ..repositories import education_membership_credits as credits
from ..repositories import education_membership_billing_operations as billing_operations
from ..repositories import education_billing_followups as billing_followups
from .education_billing_followup_service import legacy_coverage,legacy_coverage_details,verify_local_owner
from .education_membership_billing_service import BillingReview
from .education_membership_terms import CoveragePeriod,MembershipGrant
from . import intro_completion_special_offer_checkout_eligibility as intro
from . import welcome_email_service, meta_capi_service


class EducationSettlementError(ValueError):
    pass


def _ref(value):
    return value.get('id') if isinstance(value,Mapping) else value


def validate_paid_session(order,terms,session):
    metadata=session.get('metadata') or {}
    environment=terms['frozen_terms']['provider_environment']
    if (session.get('object')!='checkout.session' or session.get('mode')!='payment'
        or session.get('status')!='complete' or session.get('subscription') is not None
        or type(session.get('livemode')) is not bool or session['livemode']!=(environment=='live')
        or type(session.get('amount_total')) is not int or session['amount_total']!=order['amount_cents']
        or session.get('currency')!=order['currency'] or session.get('client_reference_id')!=str(order['id'])
        or metadata.get('order_id')!=str(order['id']) or metadata.get('user_id')!=str(order['user_id'])
        or metadata.get('terms_version')!='education_package_v3'
        or not metadata.get('checkout_attempt_id')
        or not isinstance(session.get('id'),str) or not session['id'].startswith('cs_')
        or _ref(session.get('customer'))!=order.get('stripe_customer_id') or not order.get('stripe_customer_id')
        or order.get('stripe_checkout_id') not in (None,session['id'])
        or order.get('stripe_subscription_id') is not None
        or type(session.get('created')) is not int):
        raise EducationSettlementError('Payment session does not match frozen education order')
    reference=_ref(session.get('payment_intent'))
    if order['amount_cents']==0:
        if session.get('payment_status')!='no_payment_required' or reference is not None:
            raise EducationSettlementError('Invalid no-cost provider completion')
        reference=session['id']
    elif session.get('payment_status')!='paid' or not isinstance(reference,str) or not re.fullmatch(r'pi_[A-Za-z0-9]+',reference):
        raise EducationSettlementError('Education payment is not proven paid')
    if order.get('provider_payment_reference') not in (None,reference):
        raise EducationSettlementError('Order already names another economic payment')
    return reference


async def _verified_finite_coverage(conn,user_id,member):
    # Kept as the source-aware refund caller's compatibility surface. Unknown
    # old receipts are review work, never invented coverage or a new-buy veto.
    periods,_=await legacy_coverage(conn,user_id,member)
    return periods


def has_active_buyer_identity(identity, user_id):
    return bool(
        identity
        and str(identity.get("user_id")) == user_id
        and str(identity.get("auth_user_id")) == user_id
        and identity.get("deletion_state") == "active"
        and not identity.get("deletion_review_required")
        and not any(identity.get(key) for key in ("tombstoned_at", "anonymized_at", "deletion_requested_at"))
    )


async def _validate_identity(conn,user_id):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT s.*,u.id AS auth_user_id FROM app.auth_subjects s
            LEFT JOIN auth.users u ON u.id=s.user_id WHERE s.user_id=%s""",(user_id,))
        identity=await cur.fetchone()
    if not has_active_buyer_identity(identity, user_id):
        raise EducationSettlementError('Education buyer identity requires reconciliation')


async def _validate_snapshot(conn,order,terms):
    from .special_offer_checkout_service import _special_offer_snapshot_signature
    rows=await orders.list_special_offer_order_courses(order['id'],conn=conn)
    frozen=terms['frozen_terms'];context=frozen['authorized_acquisition_context']
    if ([str(r['course_id']) for r in rows]!=frozen['ordered_course_ids']
        or [r['position'] for r in rows]!=list(range(1,len(rows)+1))
        or _special_offer_snapshot_signature(rows)!=context['snapshot_signature']
        or any(str(r['teacher_id'])!=frozen['teacher_id'] or str(r['special_offer_id'])!=str(order['special_offer_id'])
               or r['special_offer_state_hash']!=context['state_hash'] or r['snapshot_signature']!=context['snapshot_signature'] for r in rows)):
        raise EducationSettlementError('Education snapshot no longer matches frozen authority')


async def _apply_credit_to_membership(conn,user_id,member,credit,order):
    # A genuine unlimited premium grant survives. A free/null base is not
    # unlimited premium and therefore becomes the finite purchased right.
    if member and member.get('source') in ('coupon','invitation','teacher_manual_grant') and member.get('expires_at') is None and member.get('status')=='active':
        return member
    canceled=bool(member and (member.get('status')=='canceled' or member.get('canceled_at')))
    return await memberships.upsert_membership_record(user_id,source=(member or {}).get('source') if (member or {}).get('provider_subscription_id') else 'purchase',
        status='canceled' if canceled else 'active',effective_at=min((member or {}).get('effective_at') or credit.training_start,credit.training_start),
        expires_at=credit.period.end,canceled_at=(member or {}).get('canceled_at'),ended_at=None,
        provider=(member or {}).get('provider') or 'stripe',provider_customer_id=(member or {}).get('provider_customer_id') or order['stripe_customer_id'],
        provider_subscription_id=(member or {}).get('provider_subscription_id'),conn=conn)


async def _settle(conn,*,order_id,user_id,session,event_id,no_cost_attempt_id):
    # CRED's infrastructure preparation precedes the domain lock order. It
    # grants nothing; all identity/payment authority is checked below.
    await course_enrollments.prepare_order_enrollment_mutation(conn=conn,user_id=user_id,order_id=order_id,order_type='special_offer')
    await membership_support.lock_membership_subject(user_id,conn=conn)
    await _validate_identity(conn,user_id)
    relation=await registry.open_for_user(conn,user_id)
    order=await orders.get_education_order_for_update(order_id,conn=conn)
    if not order or str(order['user_id'])!=user_id: raise EducationSettlementError('Education order buyer mismatch')
    terms=await orders.get_education_order_terms(order,conn=conn)
    await _validate_snapshot(conn,order,terms)
    frozen=terms['frozen_terms'];context=frozen['authorized_acquisition_context'];environment=frozen['provider_environment']
    if order['status']=='refunded': return {'status':'refunded','order_id':order_id,'created_count':0,'existing_count':0}
    if order['status'] not in ('pending','paid'): raise EducationSettlementError('Education order cannot settle')
    local_no_cost=session is None
    if local_no_cost:
        if order['amount_cents']!=0 or no_cost_attempt_id is None or order.get('stripe_checkout_id'):
            raise EducationSettlementError('Local completion requires a verified zero-price order without provider session')
        attempt_id=str(no_cost_attempt_id);reference='education_no_cost:'+order_id
        paid_payload={'object':'aveli.education_no_cost_completion','authority_id':frozen['authority_id'],
            'order_id':order_id,'quote_id':terms['quote_id'],'metadata':{'user_id':user_id}}
        provider_created=int(terms['accepted_at'].timestamp())
    else:
        reference=validate_paid_session(order,terms,session);attempt_id=session['metadata']['checkout_attempt_id']
        paid_payload=dict(session);provider_created=session['created']
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT * FROM app.checkout_attempts WHERE id=%s AND user_id=%s',(attempt_id,user_id))
        attempt=await cur.fetchone()
        if (not attempt or str(attempt['order_id'])!=order_id
            or attempt['runtime_channel']!=checkout_attempts.SPECIAL_OFFER_RUNTIME_CHANNEL
            or attempt['product_key']!='special_offer:'+str(order['special_offer_id'])
            or (not local_no_cost and attempt['stripe_checkout_id'] not in (None,session['id']))):
            raise EducationSettlementError('Education payment attempt mismatch')
        if not local_no_cost:
            await cur.execute('SELECT user_id FROM app.stripe_customers WHERE customer_id=%s',(order['stripe_customer_id'],))
            owners=await cur.fetchall()
            if len(owners)!=1 or str(owners[0]['user_id'])!=user_id:
                raise EducationSettlementError('Education customer ownership mismatch')
    await payments.lock_special_offer_payment_reference(reference,conn=conn)
    lookup=dict(order_id=order_id,reference=reference,amount_cents=order['amount_cents'],currency=order['currency'],
                environment=environment,buyer_user_id=user_id,event_id=event_id,conn=conn)
    payment=await payments.get_exact_special_offer_payment(**lookup)
    receipt=(order.get('metadata') or {}).get('education_fulfillment')
    if receipt:
        if (not isinstance(receipt,Mapping) or order['status']!='paid'
            or receipt.get('schema_version')!='education_fulfillment_v1'
            or receipt.get('order_id')!=order_id or receipt.get('user_id')!=user_id
            or receipt.get('course_ids')!=frozen['remaining_course_ids']
            or not payment or receipt.get('payment_id')!=str(payment['id']) or receipt.get('payment_reference')!=reference):
            raise EducationSettlementError('Education receipt payment mismatch')
        entries=await credits.journal(conn,user_id)
        grant=next((g for g in entries if isinstance(g,MembershipGrant) and g.id==receipt.get('credit_id') and g.order_id==order_id),None)
        if (grant is None or grant.months!=terms['included_membership_months']
            or receipt.get('education_start')!=grant.training_start.isoformat()
            or receipt.get('education_end')!=grant.training_end.isoformat()
            or receipt.get('membership_credit_end')!=grant.period.end.isoformat()):
            raise EducationSettlementError('Education receipt credit mismatch')
        return {'status':'fulfilled','order_id':order_id,'created_count':0,'existing_count':len(frozen['remaining_course_ids'])}
    if payment is None:
        await payments.record_payment(order_id=order_id,provider='stripe',provider_reference=reference,status='paid',
            amount_cents=order['amount_cents'],currency=order['currency'],provider_environment=environment,
            provider_event_id=event_id,metadata={'terms_version':'education_package_v3','quote_id':terms['quote_id'],'no_cost':local_no_cost},
            payload=paid_payload,conn=conn)
        payment=await payments.get_exact_special_offer_payment(**lookup)
    from .payment_settlement import assert_payment_recorded_before_entitlement
    assert_payment_recorded_before_entitlement(payment_recorded=payment is not None)
    if order['status']!='paid':
        order=await payments.mark_order_paid(order_id,payment_intent=None if local_no_cost else _ref(session.get('payment_intent')),
            checkout_id=None if local_no_cost else session['id'],customer_id=order['stripe_customer_id'],provider='stripe',
            provider_checkout_id=None if local_no_cost else session['id'],provider_payment_reference=reference,
            provider_customer_id=order['stripe_customer_id'],provider_environment=environment,conn=conn)
    # Intro eligibility was accepted before its deadline. Settlement uses that
    # immutable authority and the actual provider creation time, not now().
    intro_session={'created':provider_created,'metadata':context}
    validated=intro.validate_settlement_metadata(order=order,session=intro_session,order_metadata=context,session_metadata=context,
        order_id=order_id,user_id=user_id,special_offer_id=str(order['special_offer_id']))
    if validated:
        await intro.consume_for_settlement(validated={**validated,'checkout_id':reference if local_no_cost else session['id'],
            'special_offer_id':str(order['special_offer_id']),'user_id':user_id},session=intro_session,conn=conn)
    now=await membership_support.read_decision_clock(conn=conn)
    member=await memberships.get_membership(user_id,conn=conn)
    coverage,coverage_issues,coverage_sources,unresolved_sources=await legacy_coverage_details(conn,user_id,member)
    credit,created=await credits.grant(conn,user_id=user_id,order_id=order_id,months=terms['included_membership_months'],
        fulfilled_at=now,source_event_id='education-order:'+order_id,other_verified_coverage=coverage)
    if not created: raise EducationSettlementError('Education grant exists without atomic receipt')
    fulfillment=await course_enrollments.fulfill_special_offer_order_snapshot(order_id=order_id,user_id=user_id,
        special_offer_id=str(order['special_offer_id']),conn=conn)
    await _apply_credit_to_membership(conn,user_id,member,credit,order)
    # A new paid package must not inherit the old billing relation's failure.
    # Enqueue only locally consistent existing relations; unknown ownership is
    # a durable order-bound promise, resolved outside this transaction.
    operation=None
    reasons=list(coverage_issues)
    try:
        if relation:
            await verify_local_owner(conn,user_id=user_id,customer_id=order['stripe_customer_id'],relation=relation,member=member)
            if relation['environment']!=environment or relation['state'] in ('pending','unknown','manual_review'):
                raise BillingReview('billing_relation_requires_review')
        if relation and not reasons:
            operation=await billing_operations.enqueue_credit_change(conn,relation=relation,user_id=user_id,credit_id=credit.id,entitlement_end=credit.period.end)
    except BillingReview as exc:
        reasons.append(str(exc))
    await billing_followups.create(conn,order=order,credit_id=credit.id,now=now,reasons=reasons,operation=operation,relation=relation,
        unresolved_sources=unresolved_sources,coverage_sources=coverage_sources)
    receipt={'schema_version':'education_fulfillment_v1','order_id':order_id,'user_id':user_id,'payment_id':str(payment['id']),
        'payment_reference':reference,'credit_id':credit.id,'education_start':credit.training_start.isoformat(),
        'education_end':credit.training_end.isoformat(),'membership_credit_end':credit.period.end.isoformat(),
        'course_ids':frozen['remaining_course_ids'],'created_enrollment_ids':fulfillment['created_enrollment_ids'],
        'billing_operation_id':str(operation['id']) if operation else None,'fulfilled_at':now.isoformat()}
    await orders.write_education_fulfillment(order_id,receipt,conn=conn)
    # The worker may send only after this payment and fulfillment commit.
    # Record the same verified amount/currency and settlement clock atomically.
    await meta_capi_service.record_paid_order(
        order, amount_cents=order['amount_cents'], currency=order['currency'],
        paid_at=now, conn=conn,
    )
    await welcome_email_service.queue_welcome_email(user_id=user_id,variant='course',order_id=order_id,
        course_ids=tuple(frozen['remaining_course_ids']),conn=conn)
    return {'status':'fulfilled','order_id':order_id,'created_count':fulfillment['created_count'],
            'existing_count':fulfillment['existing_count']}


async def settle_education_checkout(*,order_id,user_id,session=None,event_id=None,no_cost_attempt_id=None,conn=None):
    async def execute(active):
        async with active.transaction():
            return await _settle(active,order_id=str(order_id),user_id=str(user_id),session=session,event_id=event_id,no_cost_attempt_id=no_cost_attempt_id)
    if conn is not None: return await execute(conn)
    async with pool.connection() as owned:
        result=await execute(owned)
        await owned.commit()
        return result
