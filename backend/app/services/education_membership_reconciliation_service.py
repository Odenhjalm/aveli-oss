"""Read-only invariant report and explicit import of verified billing identities."""
import asyncio
import hashlib
from datetime import datetime, timezone
from .education_package_cutover_service import rows, digest
from . import membership_billing_registry_service as registry
from .education_membership_billing_worker import transaction
from .education_membership_billing_service import subscription_identity, cancellation, timestamp
from .education_membership_access_service import projection

QUERIES={
 'C':"SELECT user_id::text AS id FROM app.membership_billing_registry WHERE state<>'closed' GROUP BY user_id HAVING count(*)>1",
 'D':"SELECT id::text AS id FROM app.education_membership_billing_operations WHERE state IN ('pending','processing','provider_confirmation_pending','manual_review') AND created_at<now()-interval '15 minutes' AND available_at<=now()",
 'E':"""SELECT id::text AS id FROM app.membership_billing_registry WHERE state<>'closed' AND cancel_intent=false
       AND desired_version>0 AND confirmed_version=desired_version AND
       provider_confirmed_renewal_at IS NOT NULL AND abs(extract(epoch FROM provider_confirmed_renewal_at-desired_renewal_at))>1""",
 'F':"""SELECT p.id::text AS id FROM app.education_membership_paid_periods p
       JOIN app.membership_billing_registry r ON r.id=p.relation_id
       WHERE p.period_start<r.billing_not_before AND EXISTS (
        SELECT 1 FROM app.education_membership_billing_operations o WHERE o.relation_id=r.id
        AND o.state='confirmed' AND o.operation_kind IN ('set_trial','atomic_resume_to_trial','set_void_pause')
        AND p.period_start>=o.confirmed_at AND p.period_start<(o.payload->>'target_at')::timestamptz)""",
 'G':"""SELECT o.id::text AS id FROM app.special_offers o JOIN app.special_offer_prepare_readiness_surface r ON r.special_offer_id=o.id
       WHERE o.terms_version='education_package_v3' AND o.sellable AND
       (o.prepared_commerce_terms_hash IS DISTINCT FROM app.compute_special_offer_commerce_terms_hash(o.id,o.teacher_id,o.price_amount_cents,o.price_currency)
       OR NOT r.image_current)""",
 'H':"SELECT id::text AS id FROM app.external_purchase_reports WHERE state<>'confirmed' AND available_at<=now() AND created_at<now()-interval '24 hours'",
 'I':"SELECT id::text AS id FROM app.membership_billing_registry WHERE state='manual_review'",
}

def count_check(name,ids):
    values=sorted(set(ids));return {'id':name,'ok':not values,'count':len(values),'md5':hashlib.md5(','.join(values).encode()).hexdigest() if values else '','expected':'0'}

async def database_checks(conn):
    result=[]
    for name,query in QUERIES.items():
        result.append(count_check(name,[r['id'] for r in await rows(conn,query)]))
    missing=[];now=datetime.now(timezone.utc)
    members=await rows(conn,"SELECT DISTINCT c.user_id::text AS id,m.expires_at FROM app.education_membership_credits c LEFT JOIN app.memberships m ON m.user_id=c.user_id")
    for member in members:
        state=await projection(conn,member['id'],now=now)
        if state['active_end'] and (member['expires_at'] is None or member['expires_at']<state['active_end']):
            # Unlimited explicit gifts are handled by the canonical source.
            evidence=await rows(conn,"SELECT source::text,status::text,expires_at FROM app.memberships WHERE user_id=%s",(member['id'],))
            if not evidence or evidence[0]['expires_at'] is not None or evidence[0]['status']!='active' or evidence[0]['source'] not in ('coupon','referral','invitation','teacher_manual_grant'):
                missing.append(member['id'])
    result.append(count_check('J',missing));return result

async def import_relations(db_pool,client,*,execute=False,after_user_id=None,limit=100):
    """Complete customer inventories before any writes; no provider mutations.

    The cursor permits a full bounded sweep. Failed/ambiguous identities stay
    isolated and are returned as digest-only findings, never silently admitted.
    """
    if not 1<=limit<=1000:raise ValueError('invalid_reconciliation_limit')
    async with db_pool.connection() as conn:
        customers=await rows(conn,"""SELECT user_id::text AS id,customer_id FROM app.stripe_customers
            WHERE (%s::uuid IS NULL OR user_id>%s::uuid) ORDER BY user_id LIMIT %s""",(after_user_id,after_user_id,limit+1))
        await conn.rollback()
    page=customers[:limit];unresolved=[];imported=0;observed=0;drift=[]
    for customer in page:
        try:
            subscriptions=await asyncio.to_thread(client.subscriptions,customer['customer_id'])
            valid=(len({s.get('id') for s in subscriptions})==len(subscriptions) and all(
                s.get('customer')==customer['customer_id'] and s.get('livemode') is (client.environment=='live')
                and s.get('status') in ('active','trialing','past_due','paused','unpaid','incomplete','canceled','incomplete_expired') for s in subscriptions))
            open_subs=[s for s in subscriptions if s.get('status') not in ('canceled','incomplete_expired')]
            if not valid or len(open_subs)>1:unresolved.append(customer['id'])
            if execute:
                async with transaction(db_pool) as conn:
                    ok=await registry.import_verified_customer_subscriptions(user_id=customer['id'],provider_environment=client.environment,
                        customer_id=customer['customer_id'],subscriptions=subscriptions,listing_complete=valid,conn=conn)
                if ok:imported+=1
                elif customer['id'] not in unresolved:unresolved.append(customer['id'])
            async with db_pool.connection() as conn:
                relations=await rows(conn,"SELECT * FROM app.membership_billing_registry WHERE user_id=%s AND state<>'closed'",(customer['id'],))
                await conn.rollback()
            for relation in relations:
                if not relation['desired_version'] or relation['confirmed_version']!=relation['desired_version']:continue
                sub=next((s for s in subscriptions if s['id']==relation['provider_subscription_id']),None)
                if not sub:drift.append(customer['id']);continue
                identity=subscription_identity(sub,relation)
                async with db_pool.connection() as conn:
                    operations=await rows(conn,"SELECT payload FROM app.education_membership_billing_operations WHERE relation_id=%s AND desired_version=%s AND state='confirmed' AND operation_kind<>'reconcile_only' ORDER BY confirmed_at DESC LIMIT 1",(relation['id'],relation['desired_version']))
                    await conn.rollback()
                if not operations or operations[0]['payload'].get('identity')!=identity:
                    drift.append(customer['id']);continue
                if cancellation(sub):
                    if not relation['cancel_intent']:drift.append(customer['id'])
                    continue
                if relation['cancel_intent']:drift.append(customer['id']);continue
                pause=sub.get('pause_collection')
                if relation['provider_confirmed_renewal_at']:
                    if pause or not sub.get('trial_end') or abs((timestamp(sub['trial_end'])-relation['provider_confirmed_renewal_at']).total_seconds())>1:
                        drift.append(customer['id'])
                elif not pause or pause.get('behavior')!='void' or pause.get('resumes_at'):drift.append(customer['id'])
            observed+=1
        except Exception:
            unresolved.append(customer['id'])
            # No raw SDK message, credentials, addresses or subscription IDs.
    return {'read_only':not execute,'observed':observed,'imported':imported,'checks':[count_check('provider_inventory',unresolved),count_check('provider_drift',drift)],
        'next_cursor':page[-1]['id'] if len(customers)>limit else None}
