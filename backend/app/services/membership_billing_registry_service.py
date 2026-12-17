"""Backend-only billing admission and observations of verified provider facts.

No mail address is an ownership proof. Network verification precedes these
short database transactions; an unknown outcome keeps the reservation open.
"""
from collections.abc import Mapping
from contextlib import asynccontextmanager
import hashlib
import json
from uuid import UUID

from psycopg.rows import dict_row
from ..db import pool
from ..repositories import membership_billing_registry as registry
from ..repositories import membership_support


class BillingRelationError(RuntimeError):
    status_code=409
    recovery_action=None
    def __init__(self, code='billing_relation_conflict'):
        super().__init__(code)
        self.code=self.error_code=self.detail=code
        self.message=('Vi behöver kontrollera ditt befintliga medlemskap innan ett nytt köp kan fortsätta.'
                      if code=='billing_relation_conflict' else 'Vi behöver kontrollera kopplingen till ditt betalmedlemskap.')


@asynccontextmanager
async def transaction(user_id, conn=None):
    if conn is not None:
        await membership_support.lock_membership_subject(str(user_id),conn=conn)
        yield conn
    else:
        async with membership_support.membership_grant_transaction(str(user_id)) as owned:
            yield owned


def environment(value):
    if value not in ('test','live'): raise BillingRelationError('billing_identity_unresolved')
    return value


async def reserve_start(*,user_id,provider,provider_environment,reservation_id,customer_id=None,conn,
                        verified_ended_subscription_id=None):
    """Reservation must commit before any provider create call."""
    user_id=str(UUID(str(user_id)));reservation_id=str(UUID(str(reservation_id)))
    environment(provider_environment)
    if provider not in ('stripe','apple'): raise BillingRelationError('billing_identity_unresolved')
    relation=await registry.open_for_user(conn,user_id)
    if verified_ended_subscription_id:
        if relation and relation['provider']==provider and relation['environment']==provider_environment and relation['provider_subscription_id']==verified_ended_subscription_id:
            await registry.observe(conn,relation,state='closed',fingerprint={'terminal_proof':'canonical_provider_readback'},cancel_intent=True)
            relation=None
    if relation:
        fingerprint=relation['provider_fingerprint']
        if (relation['provider']==provider and relation['environment']==provider_environment
            and fingerprint.get('reservation_id')==reservation_id
            and relation['state'] in ('pending','unknown') and relation['provider_subscription_id'] is None
            and (not customer_id or not relation['provider_customer_id'] or customer_id==relation['provider_customer_id'])):
            return relation
        raise BillingRelationError()
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT provider,provider_subscription_id FROM app.memberships WHERE user_id=%s',(user_id,))
        membership=await cur.fetchone()
    if membership and membership['provider_subscription_id']:
        old_provider='apple' if membership['provider']=='apple_iap' else membership['provider']
        old_id=membership['provider_subscription_id']
        prior=await registry.by_subscription(conn,old_provider,provider_environment,old_id)
        if not prior or prior['state']!='closed':
            if old_provider!=provider or old_id!=verified_ended_subscription_id:
                raise BillingRelationError('billing_identity_unresolved')
            await registry.insert(conn,user_id=user_id,provider=provider,environment=provider_environment,state='closed',
                subscription_id=old_id,fingerprint={'terminal_proof':'canonical_provider_readback'},cancel_intent=True)
    return await registry.insert(conn,user_id=user_id,provider=provider,environment=provider_environment,state='pending',
        customer_id=customer_id,fingerprint={'reservation_id':reservation_id})


async def mark_creation_unknown(*,user_id,reservation_id,conn):
    relation=await registry.open_for_user(conn,str(user_id))
    if relation and relation['state'] in ('pending','unknown') and relation['provider_fingerprint'].get('reservation_id')==str(reservation_id) and not relation['provider_subscription_id']:
        await registry.observe(conn,relation,state='unknown',fingerprint={'creation_outcome':'unknown'})


async def record_confirmed_cancel(user_id,subscription_id):
    async with transaction(user_id) as conn:
        await registry.request_cancel(conn,user_id,subscription_id)


async def require_same_open_relation(*,user_id,provider,subscription_id,conn):
    relation=await registry.open_for_user(conn,user_id)
    if (not relation or relation['provider']!=provider or relation['provider_subscription_id']!=subscription_id
        or relation['state'] not in ('active','trialing','past_due','paused','cancel_pending')):
        raise BillingRelationError()
    return relation


async def release_rejected_start(*,user_id,reservation_id,conn):
    """Only the create caller's definitive rejection, never a timeout/TTL."""
    relation=await registry.open_for_user(conn,str(user_id))
    if relation and relation['state']=='pending' and relation['provider_fingerprint'].get('reservation_id')==str(reservation_id) and not relation['provider_subscription_id']:
        await registry.observe(conn,relation,state='closed',fingerprint={'terminal_proof':'provider_creation_rejected'})


async def release_expired_session(*,user_id,reservation_id,session,conn=None):
    if (session.get('status')!='expired' or session.get('subscription') is not None
        or session.get('payment_status') not in ('unpaid','no_payment_required')):
        raise BillingRelationError('billing_identity_unresolved')
    async with transaction(user_id,conn) as active:
        relation=await registry.open_for_user(active,str(user_id))
        if not relation or relation['provider_fingerprint'].get('reservation_id')!=str(reservation_id): return
        if relation['provider_subscription_id'] or relation['state'] not in ('pending','unknown'): raise BillingRelationError()
        async with active.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT stripe_checkout_id,stripe_customer_id FROM app.checkout_attempts WHERE id=%s AND user_id=%s',
                              (reservation_id,user_id))
            attempt=await cur.fetchone()
        if not attempt or not attempt['stripe_checkout_id'] or attempt['stripe_checkout_id']!=session.get('id') or attempt['stripe_customer_id']!=_reference(session.get('customer')):
            raise BillingRelationError('billing_identity_unresolved')
        await registry.observe(active,relation,state='closed',fingerprint={'terminal_proof':'verified_expired_checkout','terminal_session_id':session['id']})


def _reference(value):
    return value.get('id') if isinstance(value,Mapping) else value


async def observe_verified_subscription(*,user_id,provider,provider_environment,subscription_id,customer_id,state,
                                        evidence, cancel_intent=False,conn=None):
    """Accept a provider-verified identity, serialized against every start path.

    False means a durable conflict. The caller must not overwrite entitlements.
    """
    environment(provider_environment)
    if provider not in ('stripe','apple'): raise BillingRelationError('billing_identity_unresolved')
    if state not in ('active','trialing','past_due','paused','cancel_pending','closed','unknown') or not subscription_id:
        raise BillingRelationError('billing_identity_unresolved')
    async with transaction(user_id,conn) as active:
        if provider=='stripe':
            async with active.cursor(row_factory=dict_row) as cur:
                await cur.execute('SELECT user_id FROM app.stripe_customers WHERE customer_id=%s',(customer_id,))
                owners=await cur.fetchall()
            if len(owners)!=1 or str(owners[0]['user_id'])!=str(user_id):
                raise BillingRelationError('billing_identity_unresolved')
        relation=await registry.open_for_user(active,str(user_id))
        bound=await registry.by_subscription(active,provider,provider_environment,subscription_id)
        if bound and str(bound['user_id'])!=str(user_id): raise BillingRelationError('billing_identity_unresolved')
        if bound and bound['state']=='closed': return True if state=='closed' else None
        if relation and bound and relation['id']==bound['id']:
            previous=(relation['provider_fingerprint'].get('verified_observation') or {}).get('created')
            incoming=evidence.get('created')
            if type(previous) is int and type(incoming) is int and incoming<previous:
                return None
        if state=='closed' and not bound:
            await registry.insert(active,user_id=str(user_id),provider=provider,environment=provider_environment,state='closed',
                subscription_id=subscription_id,customer_id=customer_id,fingerprint={'verified_observation':dict(evidence)},cancel_intent=True)
            return True
        if relation and (relation['provider']!=provider or relation['environment']!=provider_environment
                         or relation['provider_subscription_id'] not in (None,subscription_id)
                         or relation['provider_customer_id'] not in (None,customer_id)):
            digest=hashlib.sha256(json.dumps(evidence,sort_keys=True,default=str).encode()).hexdigest()
            await registry.observe(active,relation,state='manual_review',fingerprint={'conflict_digest':digest},
                cancel_intent=relation['cancel_intent'],reason='multiple_or_mismatched_provider_relations')
            await membership_support.insert_billing_log(user_id=str(user_id),step='membership_billing_registry_conflict',
                info={'relation_id':str(relation['id']),'conflict_digest':digest,'requires_operator_review':True},conn=active)
            return False
        if relation and relation['state']=='manual_review': return False
        cancel_intent=cancel_intent or bool(relation and relation['cancel_intent'])
        if state not in ('closed','unknown') and cancel_intent: state='cancel_pending'
        if relation:
            return bool(await registry.observe(active,relation,state=state,subscription_id=subscription_id,customer_id=customer_id,
                fingerprint={'verified_observation':dict(evidence)},cancel_intent=cancel_intent))
        await registry.insert(active,user_id=str(user_id),provider=provider,environment=provider_environment,state=state,
            subscription_id=subscription_id,customer_id=customer_id,fingerprint={'verified_observation':dict(evidence)},cancel_intent=cancel_intent)
        return True


async def observe_stripe_event(event):
    """Called only after signature/account validation by canonical ingress."""
    kind=event.get('type','');payload=event.get('data',{}).get('object',{})
    if not kind.startswith('customer.subscription.'): return True
    customer_id=_reference(payload.get('customer'));subscription_id=payload.get('id')
    if not customer_id or not subscription_id or type(event.get('livemode')) is not bool:
        raise BillingRelationError('billing_identity_unresolved')
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT user_id FROM app.stripe_customers WHERE customer_id=%s',(customer_id,))
            rows=await cur.fetchall()
    if len(rows)!=1: raise BillingRelationError('billing_identity_unresolved')
    status=payload.get('status')
    state={'canceled':'closed','incomplete_expired':'closed','unpaid':'past_due','incomplete':'unknown'}.get(status,status)
    if payload.get('pause_collection') and state not in ('closed','unknown'): state='paused'
    return await observe_verified_subscription(user_id=str(rows[0]['user_id']),provider='stripe',
        provider_environment='live' if event['livemode'] else 'test',subscription_id=subscription_id,
        customer_id=customer_id,state=state,evidence={'event_id':event.get('id'),'created':event.get('created'),'status':status},
        cancel_intent=bool(payload.get('cancel_at_period_end') or payload.get('cancel_at')))


async def reserve_reactivation(*,user_id,order_id,customer_id,provider_environment,verified_ended_subscription_id):
    async with transaction(user_id) as conn:
        return await reserve_start(user_id=user_id,provider='stripe',provider_environment=provider_environment,
            reservation_id=order_id,customer_id=customer_id,verified_ended_subscription_id=verified_ended_subscription_id,conn=conn)


async def import_verified_customer_subscriptions(*,user_id,provider_environment,customer_id,subscriptions,listing_complete,conn=None):
    """Import the provider's complete customer listing, never create a sub."""
    environment(provider_environment)
    async with transaction(user_id,conn) as active:
        async with active.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT user_id FROM app.stripe_customers WHERE customer_id=%s',(customer_id,))
            owners=await cur.fetchall()
        if len(owners)!=1 or str(owners[0]['user_id'])!=str(user_id): raise BillingRelationError('billing_identity_unresolved')
        valid=listing_complete is True and isinstance(subscriptions,list)
        seen=set();opened=[]
        for sub in subscriptions if isinstance(subscriptions,list) else []:
            if (not isinstance(sub,Mapping) or not sub.get('id') or sub['id'] in seen
                or _reference(sub.get('customer'))!=customer_id or sub.get('livemode') is not (provider_environment=='live')
                or sub.get('status') not in ('active','trialing','past_due','paused','unpaid','incomplete','canceled','incomplete_expired')):
                valid=False;break
            seen.add(sub['id'])
            if sub.get('status') not in ('canceled','incomplete_expired'): opened.append(sub)
        relation=await registry.open_for_user(active,str(user_id))
        if not valid or len(opened)>1:
            reason='provider_inventory_incomplete' if not valid else 'multiple_provider_subscriptions'
            digest=hashlib.sha256(json.dumps(subscriptions,sort_keys=True,default=str).encode()).hexdigest()
            if relation:
                await registry.observe(active,relation,state='manual_review',fingerprint={'conflict_digest':digest},
                    cancel_intent=relation['cancel_intent'],reason=reason)
            else:
                relation=await registry.insert(active,user_id=str(user_id),provider='stripe',environment=provider_environment,state='manual_review',
                    customer_id=customer_id,fingerprint={'conflict_digest':digest})
                await registry.observe(active,relation,state='manual_review',reason=reason)
            await membership_support.insert_billing_log(user_id=str(user_id),step='membership_billing_registry_conflict',
                info={'reason':reason,'conflict_digest':digest,'requires_operator_review':True},conn=active)
            return False
        for sub in sorted(subscriptions,key=lambda s: s['status'] not in ('canceled','incomplete_expired')):
            state={'canceled':'closed','incomplete_expired':'closed','unpaid':'past_due','incomplete':'unknown'}.get(sub['status'],sub['status'])
            if sub.get('pause_collection') and state not in ('closed','unknown'): state='paused'
            if not await observe_verified_subscription(user_id=str(user_id),provider='stripe',provider_environment=provider_environment,
                subscription_id=sub['id'],customer_id=customer_id,state=state,
                evidence={'inventory_complete':True,'subscription_id':sub['id'],'status':sub['status']},
                cancel_intent=bool(sub.get('cancel_at_period_end') or sub.get('cancel_at')),conn=active):
                return False
        return True


async def reconcile_before_start(*,user_id,provider_environment,read_subscriptions):
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT customer_id FROM app.stripe_customers WHERE user_id=%s',(user_id,))
            mapping=await cur.fetchone()
    if mapping is None: return
    customer_id=mapping['customer_id']
    try:
        subscriptions=await read_subscriptions(customer_id)
    except Exception:
        await import_verified_customer_subscriptions(user_id=user_id,provider_environment=provider_environment,
            customer_id=customer_id,subscriptions=[],listing_complete=False)
        raise BillingRelationError('billing_identity_unresolved')
    if not await import_verified_customer_subscriptions(user_id=user_id,provider_environment=provider_environment,
        customer_id=customer_id,subscriptions=subscriptions,listing_complete=True):
        raise BillingRelationError()
