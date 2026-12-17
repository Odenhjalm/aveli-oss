"""Reconcile old billing after new education fulfillment, never before it.

This service reads provider evidence. Only the established billing-operation
worker may mutate a subscription. Unknown ownership stays a separate case.
"""
import asyncio
import hashlib
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from psycopg.rows import dict_row
from ..repositories import education_billing_followups as followups
from ..repositories import education_membership_credits as credits
from ..repositories import education_membership_billing_operations as operations
from ..repositories import memberships
from ..repositories import membership_billing_registry as registry
from ..repositories.membership_support import insert_billing_log
from . import membership_billing_registry_service as admission
from .education_membership_billing_service import BillingReview,verified_paid_lines
from .education_membership_terms import CoveragePeriod,MembershipGrant,project_credit_periods,contiguous_coverage_end

logger=logging.getLogger(__name__)


@asynccontextmanager
async def transaction(db_pool):
    async with db_pool.connection() as conn:
        async with conn.transaction():yield conn
        await conn.commit()


async def legacy_coverage_details(conn,user_id,member):
    """Return individually verified legacy sources and explicit review reasons.

    A malformed unrelated old receipt is never authority to undo a newly paid
    order. Valid sources are retained; unknown dates are never invented.
    """
    periods=[];reasons=[];sources=[];unresolved=[]
    def remember(period,kind,identity):
        source={'source_kind':kind,'source_id':str(identity),'period_start':period.start.isoformat(),'period_end':period.end.isoformat()}
        source['evidence_digest']=hashlib.sha256(json.dumps(source,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        periods.append(period);sources.append(source)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT EXISTS(SELECT 1 FROM app.education_membership_credits WHERE user_id=%s AND kind='grant') AS projected",(user_id,))
        education_projected=(await cur.fetchone())['projected']
    # Once education delivery has updated this mutable projection, its expiry
    # is no longer independent evidence of an older gift. The pre-delivery
    # source is captured by create(); unknown old gifts stay separate review.
    if not education_projected and member and member.get('source') in ('coupon','referral','invitation','teacher_manual_grant') and member.get('status') in ('active','canceled'):
        start,end=member.get('effective_at'),member.get('expires_at')
        if end is not None:
            try:
                period=CoveragePeriod(start,end)
                if period.end<=period.start:raise ValueError('Empty legacy coverage')
                remember(period,'membership_grant',member['membership_id'])
            except (KeyError,TypeError,ValueError):
                reasons.append('legacy_membership_coverage_unresolved')
                unresolved.append({'source_kind':'membership_grant','source_id':str(member.get('membership_id'))})
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT id,metadata->'special_offer_fulfillment' AS receipt FROM app.orders
            WHERE user_id=%s AND status='paid' AND metadata #>> '{special_offer_fulfillment,membership_delivered}'='true'
            AND metadata #>> '{special_offer_fulfillment,status}'='fulfilled'""",(user_id,))
        rows=await cur.fetchall()
    for row in rows:
        try:
            receipt=row['receipt']
            period=CoveragePeriod(datetime.fromisoformat(receipt['membership_start']),datetime.fromisoformat(receipt['membership_end']))
            if period.end<=period.start:raise ValueError('Empty legacy coverage')
            remember(period,'legacy_order',row['id'])
        except (KeyError,TypeError,ValueError):
            reasons.append('legacy_receipt_coverage_unresolved')
            unresolved.append({'source_kind':'legacy_order','source_id':str(row['id'])})
    return periods,sorted(set(reasons)),sources,unresolved


async def legacy_coverage(conn,user_id,member):
    periods,reasons,_,_=await legacy_coverage_details(conn,user_id,member)
    return periods,reasons


async def verify_local_owner(conn,*,user_id,customer_id,relation=None,member=None):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT deletion_state='active' AND deletion_requested_at IS NULL
            AND tombstoned_at IS NULL AND anonymized_at IS NULL AND NOT deletion_review_required AS active
            FROM app.auth_subjects WHERE user_id=%s""",(user_id,))
        subject=await cur.fetchone()
        if not subject or not subject['active']:raise BillingReview('billing_subject_deletion_requires_review')
        await cur.execute('SELECT user_id,customer_id FROM app.stripe_customers WHERE user_id=%s OR customer_id=%s',(user_id,customer_id))
        owners=await cur.fetchall()
    if len(owners)!=1 or str(owners[0]['user_id'])!=str(user_id) or owners[0]['customer_id']!=customer_id:
        raise BillingReview('billing_customer_ownership_requires_review')
    if relation and (str(relation['user_id'])!=str(user_id) or relation['provider']!='stripe'
        or relation['provider_customer_id']!=customer_id):
        raise BillingReview('billing_relation_ownership_requires_review')
    if member and (member.get('provider_customer_id') not in (None,customer_id)
        or (relation and member.get('provider_subscription_id') not in (None,relation['provider_subscription_id']))):
        raise BillingReview('billing_legacy_ownership_requires_review')


async def process(order,*,db_pool,make_client,now):
    value=order['metadata'][followups.KEY];user_id=str(order['user_id'])
    try:
        # Already-linked work is owned by the established provider worker. Do
        # not make another provider plan while its outcome is still unknown.
        if value.get('operation_id'):
            async with transaction(db_pool) as conn:
                if not await followups.current(conn,order):return
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute('SELECT r.*,o.state AS operation_state FROM app.education_membership_billing_operations o JOIN app.membership_billing_registry r ON r.id=o.relation_id WHERE o.id=%s AND o.user_id=%s',
                        (value['operation_id'],user_id))
                    row=await cur.fetchone()
                if row is None:raise BillingReview('billing_linked_operation_missing')
                relation=dict(row)
                if relation['cancel_intent']:
                    await followups.finish(conn,order,state='complete',now=now,resolution='cancellation_preserved');return
                if relation['state']=='manual_review' or relation['operation_state']=='manual_review':
                    await followups.finish(conn,order,state='manual_review',now=now,reason='billing_operation_requires_review',delay=900);return
                if relation['confirmed_version']>=value['desired_version'] and relation['provider_confirmed_renewal_at']:
                    await followups.finish(conn,order,state='complete',now=now,resolution='billing_confirmed');return
                await followups.finish(conn,order,state='linked',now=now);return

        client=await asyncio.to_thread(make_client)
        if client.environment!=order.get('provider_environment'):raise BillingReview('billing_environment_mismatch')
        customer=order['stripe_customer_id']
        async with transaction(db_pool) as conn:
            if not await followups.current(conn,order):return
            member=await memberships.get_membership(user_id,conn=conn)
            relation=await registry.open_for_user(conn,user_id)
            await verify_local_owner(conn,user_id=user_id,customer_id=customer,relation=relation,member=member)
        subscriptions=await asyncio.to_thread(client.subscriptions,customer)
        async with transaction(db_pool) as conn:
            if not await followups.current(conn,order):return
            imported=await admission.import_verified_customer_subscriptions(user_id=user_id,provider_environment=client.environment,
                customer_id=customer,subscriptions=subscriptions,listing_complete=True,conn=conn)
            if not imported:
                await followups.finish(conn,order,state='manual_review',now=now,reason='billing_inventory_requires_review',delay=900);return
            member=await memberships.get_membership(user_id,conn=conn)
            relation=await registry.open_for_user(conn,user_id)
            await verify_local_owner(conn,user_id=user_id,customer_id=customer,relation=relation,member=member)
            if relation and relation['state'] in ('pending','unknown','manual_review'):
                await followups.finish(conn,order,state='manual_review',now=now,reason='billing_relation_requires_review',delay=900);return
            member_sub=(member or {}).get('provider_subscription_id')
            if member_sub and not any(s.get('id')==member_sub for s in subscriptions):
                raise BillingReview('billing_legacy_subscription_not_verified')
            historical=[]
            for sub in subscriptions:
                bound=await registry.by_subscription(conn,'stripe',client.environment,sub['id'])
                if not bound or str(bound['user_id'])!=user_id:raise BillingReview('billing_subscription_owner_unresolved')
                historical.append(bound)
        # Complete provider pagination is owned by EducationStripeClient; it
        # raises instead of returning a truncated inventory. No network lock.
        snapshots=[]
        for bound in historical:
            snapshot=await asyncio.to_thread(client.snapshot,bound['provider_subscription_id'])
            snapshots.append((bound,verified_paid_lines(snapshot,bound)))
        async with transaction(db_pool) as conn:
            if not await followups.current(conn,order):return
            member=await memberships.get_membership(user_id,conn=conn)
            relation=await registry.open_for_user(conn,user_id)
            await verify_local_owner(conn,user_id=user_id,customer_id=customer,relation=relation,member=member)
            for old_bound,lines in snapshots:
                bound=await registry.by_subscription(conn,'stripe',client.environment,old_bound['provider_subscription_id'])
                await verify_local_owner(conn,user_id=user_id,customer_id=customer,relation=bound)
                if bound['id']!=old_bound['id']:raise BillingReview('billing_relation_changed')
                for line in lines:await credits.record_verified_paid_period(conn,user_id=user_id,relation=bound,verified_at=now,**line)
            _,issues,sources,unresolved=await legacy_coverage_details(conn,user_id,member)
            await followups.observe_coverage(conn,order,sources,now=now)
            found={(s['source_kind'],s['source_id']) for s in sources}
            if any((s['source_kind'],s['source_id']) not in found for s in value.get('unresolved_coverage_sources',())):
                issues.append('legacy_coverage_source_still_unresolved')
            entries=await credits.journal(conn,user_id);paid=await credits.paid_coverage(conn,user_id)
            included=await followups.included_coverage(conn,user_id)
            projected=project_credit_periods(entries,verified_paid_periods=paid,verified_included_periods=included)
            end=contiguous_coverage_end(now,[*paid,*included,*projected.values()])
            unlimited=member and member.get('status')=='active' and member.get('expires_at') is None and member.get('source') in ('coupon','referral','invitation','teacher_manual_grant')
            if end and member and not unlimited:
                await memberships.upsert_membership_record(user_id,expires_at=end,conn=conn)
            if issues:
                await followups.finish(conn,order,state='manual_review',now=now,reason=issues[0],delay=900);return
            if relation is None or relation['cancel_intent'] or relation['state']=='closed':
                await followups.finish(conn,order,state='complete',now=now,
                    resolution='cancellation_preserved' if member_sub or subscriptions else 'no_recurring_subscription');return
            if not end:raise BillingReview('billing_credit_projection_missing')
            source=next((g.id for g in reversed(entries) if isinstance(g,MembershipGrant) and g.id in projected),None)
            operation=await operations.enqueue_credit_change(conn,relation=relation,user_id=user_id,credit_id=source,entitlement_end=end)
            await followups.finish(conn,order,state='linked',now=now,relation=relation,operation=operation)
    except BillingReview as exc:
        async with transaction(db_pool) as conn:
            await followups.finish(conn,order,state='manual_review',now=now,reason=str(exc),delay=900)
    except Exception:
        # Retain the promise and a safe reason, never raw SDK/customer payload.
        async with transaction(db_pool) as conn:
            delay=(60,300,900)[min(value['attempts'],3)-1] if value['attempts']<=3 else 3600
            await followups.finish(conn,order,state='pending',now=now,reason='billing_followup_retry_required',delay=delay)


async def run_once(*,db_pool,make_client,now=None,batch_size=20):
    now=now or datetime.now(timezone.utc);count=0;after=None
    while count<batch_size:
        async with transaction(db_pool) as conn:
            page=await followups.due_page(conn,now=now,limit=min(50,batch_size-count),after=after)
        if not page:break
        for candidate in page:
            after=(candidate['created_at'],str(candidate['id']))
            try:
                async with transaction(db_pool) as conn:order=await followups.claim(conn,candidate,now=now)
                if order:
                    await process(order,db_pool=db_pool,make_client=make_client,now=now);count+=1
            except (KeyError,TypeError,ValueError):
                logger.error('education_billing_followup_invalid order=%s',hashlib.sha256(str(candidate['id']).encode()).hexdigest()[:16])
    return count


async def alert_overdue(*,db_pool,now):
    after=None
    while True:
        async with transaction(db_pool) as conn:page=await followups.alert_page(conn,now=now,after=after)
        if not page:return
        for order in page:
            after=(order['created_at'],str(order['id']))
            reference=hashlib.sha256(str(order['id']).encode()).hexdigest()
            try:
                async with transaction(db_pool) as conn:
                    incident=await followups.mark_alert(conn,order,now=now)
                    if incident is None:continue
                    if incident:
                        await insert_billing_log(user_id=str(order['user_id']),step='education_billing_followup_incident_24h',
                            info={'order_digest':reference,'reason':'billing_followup_overdue'},conn=conn)
            except (KeyError,TypeError,ValueError):
                logger.error('education_billing_followup_invalid order=%s',reference[:16]);continue
            logger.error('education_billing_followup_overdue incident=%s order=%s',incident,reference[:16])
