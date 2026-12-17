"""Verified refund inventory and source-bound, atomic education reversal."""
import asyncio
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from ..db import pool
from ..repositories import orders,payments,memberships,membership_support,course_enrollments
from ..repositories import education_membership_credits as credits
from ..repositories import membership_billing_registry as registry
from ..repositories import education_membership_billing_operations as operations
from .education_stripe_client import EducationStripeClient,reference
from .education_membership_terms import project_credit_periods,contiguous_coverage_end
from .education_package_settlement_service import _verified_finite_coverage


def is_education(order):
    return bool((order.get('metadata') or {}).get('education_package_terms'))


async def prefetch(event_type, payload, context):
    """Runs after signature verification, before acquiring the event claim."""
    if event_type != "charge.refunded":
        return None
    payment = reference(payload.get("payment_intent"))
    if not payment:
        return None
    order = await orders.get_order_by_payment_intent(payment)
    if not order and (payload.get("metadata") or {}).get("checkout_type")=="own_session":
        # A later paid event retrieves the charge and its entire refund inventory before confirmation.
        raise ValueError("Company refund precedes canonical payment")
    if order and order.get("order_type")=="own_session":
        from .company_session_checkout import platform
        client,account=await asyncio.to_thread(platform,context)
        snapshot=await asyncio.to_thread(client.refund_snapshot,payload["id"])
        return dict(snapshot,company_account=account)
    if not order:
        from .gift_card_service import capture_early_refund
        gift_snapshot = await capture_early_refund(payload, context)
        if gift_snapshot is not None:
            return gift_snapshot
        from .one_off_refund_service import find_from_paid_payment

        order = await find_from_paid_payment(payment)
        if not order:
            from .one_off_refund_service import retry_if_checkout_is_settling

            await retry_if_checkout_is_settling(payload, context)
    if not order or not (
        is_education(order) or order.get("order_type") in ("one_off", "bundle", "gift_card")
    ):
        if (payload.get("metadata") or {}).get(
            "terms_version"
        ) == "education_package_v3":
            raise ValueError("Education refund arrived before payment settlement")
        return None
    client = await asyncio.to_thread(EducationStripeClient, context)
    return await asyncio.to_thread(client.refund_snapshot,payload['id'])


def validate_inventory(order, terms, payload, snapshot):
    return validate_original_charge_refunds(
        order,
        payload,
        snapshot,
        payment=order["provider_payment_reference"],
        environment=terms["frozen_terms"]["provider_environment"],
    )


def validate_original_charge_refunds(order,payload,snapshot,*,payment,environment):
    if not snapshot:raise ValueError('Refund requires a complete provider inventory')
    charge=snapshot['charge']
    if (order['amount_cents']<=0 or not payment or not payment.startswith('pi_')
        or snapshot['environment']!=environment or type(charge.get('livemode')) is not bool
        or charge['livemode']!=(environment=='live') or payload.get('livemode')!=charge['livemode']
        or charge.get('id')!=payload.get('id') or not str(charge.get('id','')).startswith(('ch_', 'py_'))
        or reference(charge.get('payment_intent'))!=payment or reference(payload.get('payment_intent'))!=payment
        or reference(charge.get('customer'))!=order['stripe_customer_id']
        or charge.get('amount')!=order['amount_cents'] or charge.get('currency')!=order['currency']
        or charge.get('paid') is not True):
        raise ValueError('Refund inventory does not match the original payment')
    successful=[];seen=set()
    for refund in snapshot['refunds']:
        if (not isinstance(refund.get('id'),str) or not refund['id'].startswith('re_') or refund['id'] in seen
            or reference(refund.get('charge'))!=charge['id'] or reference(refund.get('payment_intent'))!=payment
            or refund.get('currency')!=order['currency'] or type(refund.get('amount')) is not int or refund['amount']<=0
            or ('livemode' in refund and refund['livemode']!=charge['livemode'])
            or refund.get('status') not in ('succeeded','pending','requires_action','failed','canceled')):
            raise ValueError('Ambiguous refund evidence')
        seen.add(refund['id'])
        if refund['status']=='succeeded':successful.append(refund)
    amount=sum(r['amount'] for r in successful)
    if amount>order['amount_cents'] or amount>charge.get('amount_refunded',-1):
        raise ValueError('Refund total exceeds verified charge')
    return successful,environment


async def _apply(conn,*,order_id,user_id,payload,snapshot,event_id):
    await course_enrollments.prepare_order_enrollment_mutation(conn=conn,user_id=user_id,order_id=order_id,order_type='special_offer')
    await membership_support.lock_membership_subject(user_id,conn=conn)
    relation=await registry.open_for_user(conn,user_id)
    order=await orders.get_education_order_for_update(order_id,conn=conn)
    if not order or str(order['user_id'])!=user_id:raise ValueError('Refund order owner mismatch')
    terms=await orders.get_education_order_terms(order,conn=conn)
    refunds,environment=validate_inventory(order,terms,payload,snapshot)
    receipt=(order.get('metadata') or {}).get('education_fulfillment')
    if order['status'] not in ('paid','refunded') or not receipt:
        raise ValueError('Refund arrived before atomic education fulfillment')
    await payments.lock_special_offer_payment_reference(order['provider_payment_reference'],conn=conn)
    for refund in refunds:
        await payments.record_education_refund(conn,order=order,refund=refund,environment=environment,event_id=event_id)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT provider_reference,amount_cents FROM app.payments WHERE order_id=%s AND provider='stripe'
            AND provider_environment=%s AND status='refunded' AND metadata->>'terms_version'='education_package_v3'
            AND metadata->>'original_payment_reference'=%s ORDER BY provider_reference""",
            (order_id,environment,order['provider_payment_reference']))
        rows=await cur.fetchall()
    total=sum(r['amount_cents'] for r in rows)
    if total>order['amount_cents']:raise ValueError('Recorded refunds exceed original payment')
    if total<order['amount_cents']:return {'status':'partial','refunded_amount_cents':total}
    if order['status']=='refunded':
        if not (order.get('metadata') or {}).get('education_refund'):raise ValueError('Refund receipt missing')
        return {'status':'refunded','refunded_amount_cents':total}
    now=await membership_support.read_decision_clock(conn=conn)
    reversal,created=await credits.reverse_remaining(conn,user_id=user_id,order_id=order_id,occurred_at=now,
        source_event_id='education-refund:'+order_id)
    if not created:raise ValueError('Refund credit exists without atomic receipt')
    removed=await course_enrollments.revoke_exclusive_education_enrollments(conn,order=order,receipt=receipt)
    member=await memberships.get_membership(user_id,conn=conn)
    entries=await credits.journal(conn,user_id);paid=await credits.paid_coverage(conn,user_id)
    from ..repositories.education_billing_followups import included_coverage
    included=await included_coverage(conn,user_id)
    periods=project_credit_periods(entries,verified_paid_periods=paid,verified_included_periods=included)
    other=await _verified_finite_coverage(conn,user_id,member)
    end=contiguous_coverage_end(now,[*paid,*included,*other,*periods.values()])
    unlimited=member and member['source'] in ('coupon','referral','invitation','teacher_manual_grant') and member['expires_at'] is None
    if member and not unlimited:
        await memberships.upsert_membership_record(user_id,expires_at=end,
            status='canceled' if member.get('canceled_at') or (relation and relation['cancel_intent']) else ('active' if end>now else 'expired'),
            allow_downgrade=True,conn=conn)
    operation=await operations.enqueue_credit_change(conn,relation=relation,user_id=user_id,credit_id=reversal.id,entitlement_end=end)
    await orders.mark_order_refunded(order_id,payment_intent=order['provider_payment_reference'],conn=conn)
    refund_receipt={'schema_version':'education_refund_v1','refunded_at':now.isoformat(),
        'original_payment_reference':order['provider_payment_reference'],'refund_ids':[r['provider_reference'] for r in rows],
        'refunded_amount_cents':total,'reversal_id':reversal.id,'removed_enrollment_ids':removed,
        'billing_operation_id':str(operation['id']) if operation else None,'access_ends_at':end.isoformat()}
    async with conn.cursor() as cur:
        await cur.execute("""UPDATE app.orders SET metadata=metadata || %s,updated_at=now()
            WHERE id=%s AND status='refunded' AND NOT (metadata ? 'education_refund')""",
            (Jsonb({'education_refund':refund_receipt}),order_id))
        if cur.rowcount!=1:raise ValueError('Refund receipt collision')
    return {'status':'refunded','refunded_amount_cents':total}


async def apply_verified_refund(*,order_id,user_id,payload,snapshot,event_id=None,conn=None):
    kwargs=dict(order_id=str(order_id),user_id=str(user_id),payload=payload,snapshot=snapshot,event_id=event_id)
    if conn is not None:
        async with conn.transaction():return await _apply(conn,**kwargs)
    async with pool.connection() as active:
        async with active.transaction():result=await _apply(active,**kwargs)
        await active.commit()
        return result
