"""Leased reconciliation worker. No provider call holds a database transaction."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,timedelta,timezone
import logging
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import stripe
from ..db import pool
from ..config import settings
from ..stripe_mode import resolve_stripe_context
from ..repositories import education_membership_billing_operations as work
from ..repositories import education_membership_credits as credits
from ..repositories import education_billing_followups as followups
from ..repositories.membership_support import insert_billing_log
from .education_membership_terms import project_credit_periods,contiguous_coverage_end
from .education_stripe_client import EducationStripeClient
from .education_membership_billing_service import (
    BillingReview,digest,subscription_identity,verified_paid_lines,plan_operation,readback_matches,cancellation,
)

logger=logging.getLogger(__name__)
_worker_task=None


@asynccontextmanager
async def transaction(db_pool):
    async with db_pool.connection() as conn:
        async with conn.transaction(): yield conn
        await conn.commit()


async def current(conn,operation):
    relation=await work.lock_relation(conn,operation['relation_id'],operation['user_id'])
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT state,lease_until FROM app.education_membership_billing_operations WHERE id=%s FOR UPDATE',(operation['id'],))
        row=await cur.fetchone()
        if row['state']!='processing' or row['lease_until']!=operation['lease_until']: return None
    return relation


async def refresh_coverage(conn,relation,snapshot,now):
    for line in verified_paid_lines(snapshot,relation):
        await credits.record_verified_paid_period(conn,user_id=str(relation['user_id']),relation=relation,verified_at=now,**line)
    journal=await credits.journal(conn,str(relation['user_id']));paid=await credits.paid_coverage(conn,str(relation['user_id']))
    included=await followups.included_coverage(conn,str(relation['user_id']))
    projected=project_credit_periods(journal,verified_paid_periods=paid,verified_included_periods=included)
    end=max((p.end for p in projected.values()),default=None)
    if end and relation['desired_renewal_at'] and end>relation['desired_renewal_at']:
        source=next(g.id for g in reversed(journal) if g.id in projected)
        await work.enqueue_credit_change(conn,relation=relation,user_id=str(relation['user_id']),credit_id=source,entitlement_end=end,available_at=now)
        relation=await work.lock_relation(conn,relation['id'],relation['user_id'])
    if end:
        # Never lower another source's projection. Full source-aware lifecycle
        # reconciliation (including refunds) uses the same journal in EM26/27.
        await conn.execute("""UPDATE app.memberships SET expires_at=GREATEST(expires_at,%s),updated_at=now()
            WHERE user_id=%s AND source='purchase' AND expires_at IS NOT NULL""",(end,relation['user_id']))
    coverage=contiguous_coverage_end(now,paid)
    await conn.execute('UPDATE app.membership_billing_registry SET paid_coverage_end=%s,updated_at=%s WHERE id=%s',
        (coverage if coverage>now else None,now,relation['id']))
    return relation


async def complete(conn,operation,relation,snapshot,now,*,reason=None):
    sub=snapshot['subscription']
    observed={'api_version':snapshot['api_version'],'observed_at':now.isoformat(),
        'subscription_digest':digest(sub),'outcome':reason or 'provider_confirmed',
        'trial_end':sub.get('trial_end'),'pause_collection':sub.get('pause_collection')}
    applied=await work.finish_operation(conn,operation,state='confirmed',now=now,observed=observed,request_id=snapshot.get('request_id'))
    if not applied or reason is not None or operation['desired_version']!=relation['desired_version']: return
    next_at=None if operation['operation_kind']=='set_void_pause' else datetime.fromtimestamp(operation['payload']['parameters']['trial_end'],timezone.utc)
    await conn.execute("""UPDATE app.membership_billing_registry SET confirmed_version=%s,provider_confirmed_renewal_at=%s,
        provider_fingerprint=provider_fingerprint||%s,last_observed_at=%s,updated_at=%s
        WHERE id=%s AND desired_version=%s AND cancel_intent=false""",
        (operation['desired_version'],next_at,Jsonb({'education_billing':observed}),now,now,relation['id'],operation['desired_version']))


async def record_cancel(conn,relation,now):
    if relation['state']=='closed': return
    await conn.execute("""UPDATE app.membership_billing_registry SET cancel_intent=true,state='cancel_pending',
        last_observed_at=%s,updated_at=%s WHERE id=%s""",(now,now,relation['id']))


async def fail(operation,reason,*,manual,db_pool,now):
    async with transaction(db_pool) as conn:
        relation=await current(conn,operation)
        if relation is None: return
        attempts=operation['attempts'];delay=(60,300,900)[attempts-1] if attempts<=3 else 3600
        await work.finish_operation(conn,operation,state='manual_review' if manual else 'provider_confirmation_pending',
            now=now,error_code=reason,available_at=now+timedelta(seconds=delay))
        if manual:
            await conn.execute("""UPDATE app.membership_billing_registry SET state=CASE WHEN state='closed' THEN state ELSE 'manual_review' END,
                reconciliation_reason=%s,updated_at=%s WHERE id=%s""",(reason,now,relation['id']))


async def process(operation,relation,client,*,db_pool=pool,now=None):
    now=now or datetime.now(timezone.utc)
    try:
        if digest(operation['payload'])!=operation['payload_hash']: raise BillingReview('billing_payload_changed')
        if client.environment!=relation['environment']: raise BillingReview('billing_environment_mismatch')
        if relation['provider']!='stripe' or not relation['provider_subscription_id'] or relation['state']=='manual_review':
            raise BillingReview('billing_relation_requires_review')
        from .education_billing_followup_service import verify_local_owner
        async with transaction(db_pool) as conn:
            await verify_local_owner(conn,user_id=str(relation['user_id']),customer_id=relation['provider_customer_id'],relation=relation)
        snapshot=await asyncio.to_thread(client.snapshot,relation['provider_subscription_id'])
        subscription_identity(snapshot['subscription'],relation)
        async with transaction(db_pool) as conn:
            relation=await current(conn,operation)
            if relation is None:return
            if relation['cancel_intent'] or relation['state']=='closed' or cancellation(snapshot['subscription']):
                await record_cancel(conn,relation,now)
                await complete(conn,operation,relation,snapshot,now,reason='cancellation_preserved');return
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute("""SELECT deletion_state='active' AND deletion_requested_at IS NULL
                    AND tombstoned_at IS NULL AND anonymized_at IS NULL AND NOT deletion_review_required AS active
                    FROM app.auth_subjects WHERE user_id=%s""",(relation['user_id'],))
                subject=await cur.fetchone()
            if not subject or not subject['active']:
                raise BillingReview('billing_subject_deletion_requires_review')
            relation=await refresh_coverage(conn,relation,snapshot,now)
            if operation['operation_kind']=='reconcile_only':
                if operation['desired_version']!=relation['desired_version']:
                    await complete(conn,operation,relation,snapshot,now,reason='newer_target_queued');return
                plan=plan_operation(snapshot,relation,relation['desired_renewal_at'],now)
                if plan: await work.materialize(conn,coordinator=operation,relation=relation,plan=plan,now=now)
                await complete(conn,operation,relation,snapshot,now,reason='immutable_provider_operation_queued');return
            matched=readback_matches(operation['payload'],snapshot,relation)
            if matched=='applied':
                await complete(conn,operation,relation,snapshot,now);return
            if operation['desired_version']!=relation['desired_version'] and operation['attempts']==1:
                # We read the provider first, so an older uncertain write is
                # reconciled before the next version may run.
                await complete(conn,operation,relation,snapshot,now,reason='older_version_observed_unapplied');return
            if operation['attempts']>1 and now-operation['created_at']>=timedelta(hours=23):
                raise BillingReview('billing_idempotency_retention_requires_review')
            baseline={k:snapshot['subscription'].get(k) for k in operation['payload']['provider_before']}
            if baseline!=operation['payload']['provider_before']:
                raise BillingReview('billing_provider_state_changed')
        await asyncio.to_thread(client.update,relation['provider_subscription_id'],operation['payload']['parameters'],operation['idempotency_key'])
        observed=await asyncio.to_thread(client.snapshot,relation['provider_subscription_id'])
        async with transaction(db_pool) as conn:
            relation=await current(conn,operation)
            if relation is None:return
            matched=readback_matches(operation['payload'],observed,relation)
            if matched=='canceled':
                await record_cancel(conn,relation,now)
                await complete(conn,operation,relation,observed,now,reason='cancellation_preserved');return
            if matched!='applied':raise BillingReview('billing_provider_readback_mismatch')
            relation=await refresh_coverage(conn,relation,observed,now)
            await complete(conn,operation,relation,observed,now)
    except BillingReview as exc:
        await fail(operation,str(exc),manual=True,db_pool=db_pool,now=now)
    except stripe.error.InvalidRequestError:
        # A rejected atomic transition leaves its protective pause untouched.
        await fail(operation,'billing_provider_rejected',manual=True,db_pool=db_pool,now=now)
    except Exception:
        # No raw exception text: SDK errors may contain provider data. Retain
        # uncertainty and read back before every retry, even after key expiry.
        await fail(operation,'billing_provider_outcome_unknown',manual=False,db_pool=db_pool,now=now)


def client_factory(): return EducationStripeClient(resolve_stripe_context())


async def queue_due_transitions(db_pool,make_client,now):
    async with transaction(db_pool) as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""SELECT o.* FROM app.education_membership_billing_operations o
                JOIN app.membership_billing_registry r ON r.id=o.relation_id AND r.desired_version=o.desired_version
                WHERE o.operation_kind='set_void_pause' AND o.state='confirmed' AND r.cancel_intent=false
                  AND r.state NOT IN ('closed','manual_review') AND r.desired_renewal_at<=%s+interval '365 days'
                  AND NOT EXISTS (SELECT 1 FROM app.education_membership_billing_operations a
                    WHERE a.relation_id=o.relation_id AND a.desired_version=o.desired_version
                    AND a.operation_kind='atomic_resume_to_trial') ORDER BY o.created_at LIMIT 20""",(now,))
            due=[dict(r) for r in await cur.fetchall()]
    for operation in due:
        try:
            client=await asyncio.to_thread(make_client)
            snapshot=await asyncio.to_thread(client.snapshot,operation['payload']['subscription_id'])
            async with transaction(db_pool) as conn:
                relation=await work.lock_relation(conn,operation['relation_id'],operation['user_id'])
                if (relation['desired_version']!=operation['desired_version'] or relation['cancel_intent']
                    or relation['state'] in ('closed','manual_review')):continue
                if client.environment!=relation['environment']:raise BillingReview('billing_environment_mismatch')
                if cancellation(snapshot['subscription']):await record_cancel(conn,relation,now);continue
                relation=await refresh_coverage(conn,relation,snapshot,now)
                if relation['desired_version']!=operation['desired_version']:continue
                plan=plan_operation(snapshot,relation,relation['desired_renewal_at'],now)
                if not plan or plan['kind']!='atomic_resume_to_trial':raise BillingReview('billing_protective_pause_changed')
                await work.materialize(conn,coordinator=operation,relation=relation,plan=plan,now=now)
        except BillingReview as exc:
            async with transaction(db_pool) as conn:
                relation=await work.lock_relation(conn,operation['relation_id'],operation['user_id'])
                if relation['desired_version']==operation['desired_version'] and relation['state']!='closed':
                    await conn.execute("UPDATE app.membership_billing_registry SET state='manual_review',reconciliation_reason=%s,updated_at=%s WHERE id=%s",
                        (str(exc),now,relation['id']))
                    await insert_billing_log(user_id=str(relation['user_id']),step='education_billing_transition_review',
                        info={'operation_digest':digest(str(operation['id'])),'reason':str(exc)},conn=conn)
                    logger.error('education_billing_protective_pause_transition_requires_review')
        except Exception:
            # The indefinite void pause stays in place during outages.
            logger.error('education_billing_protective_pause_transition_retry')


async def alert_overdue(db_pool,now):
    async with transaction(db_pool) as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""SELECT id,user_id,created_at,observed_result FROM app.education_membership_billing_operations
                WHERE state IN ('pending','processing','provider_confirmation_pending','manual_review')
                  AND created_at<=%s-interval '15 minutes' ORDER BY created_at LIMIT 100""",(now,))
            rows=[dict(r) for r in await cur.fetchall()]
        for row in rows:
            observation=row['observed_result'] or {};previous=observation.get('last_alert_at')
            if previous and now-datetime.fromisoformat(previous)<timedelta(minutes=15):continue
            incident=now-row['created_at']>=timedelta(hours=24)
            if incident and not observation.get('incident_recorded'):
                await insert_billing_log(user_id=str(row['user_id']),step='education_billing_incident_24h',
                    info={'operation_digest':digest(str(row['id'])),'reason':'billing_reconciliation_overdue'},conn=conn)
                observation['incident_recorded']=True
            observation['last_alert_at']=now.isoformat()
            await conn.execute('UPDATE app.education_membership_billing_operations SET observed_result=%s WHERE id=%s',(Jsonb(observation),row['id']))
            logger.error('education_billing_overdue incident=%s operation=%s',incident,digest(str(row['id']))[:16])


async def run_once(*,db_pool=pool,make_client=client_factory,now=None,batch_size=20):
    now=now or datetime.now(timezone.utc);count=0
    from .education_billing_followup_service import run_once as followup_once,alert_overdue as followup_alert
    await followup_once(db_pool=db_pool,make_client=make_client,now=now,batch_size=batch_size)
    await queue_due_transitions(db_pool,make_client,now)
    for _ in range(batch_size):
        async with transaction(db_pool) as conn: claimed=await work.claim(conn,now)
        if not claimed:break
        operation,relation=claimed
        try:client=await asyncio.to_thread(make_client)
        except Exception:
            await fail(operation,'billing_provider_unavailable',manual=False,db_pool=db_pool,now=now);continue
        await process(operation,relation,client,db_pool=db_pool,now=now);count+=1
    await alert_overdue(db_pool,now)
    await followup_alert(db_pool=db_pool,now=now)
    return count


async def _loop():
    last_audit = None
    audit_cursor = None
    while True:
        try:
            await run_once()
            now = datetime.now(timezone.utc)
            if last_audit is None or now-last_audit >= timedelta(minutes=5):
                from .education_membership_reconciliation_service import import_relations
                from .membership_billing_invariant import evaluate_with_pool, log_fields
                local = await evaluate_with_pool(pool)
                if not local['ok']:
                    logger.error('education_membership_invariant_violation', extra=log_fields(local))
                provider = await import_relations(pool, await asyncio.to_thread(client_factory),
                    after_user_id=audit_cursor, limit=100, execute=False)
                for check in provider['checks']:
                    if not check['ok']:
                        logger.error('education_membership_provider_reconciliation check=%s count=%s digest=%s',
                            check['id'], check['count'], check['md5'])
                audit_cursor = provider['next_cursor']
                last_audit = now
        except asyncio.CancelledError:raise
        except Exception:logger.error('education_billing_worker_cycle_failed')
        await asyncio.sleep(30)


async def start_worker():
    global _worker_task
    if not settings.education_membership_billing_worker_enabled:return
    if _worker_task is None or _worker_task.done():_worker_task=asyncio.create_task(_loop())


async def stop_worker():
    global _worker_task
    if _worker_task:
        _worker_task.cancel()
        try:await _worker_task
        except asyncio.CancelledError:pass
        _worker_task=None
