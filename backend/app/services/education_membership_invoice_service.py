"""Reconcile delayed paid invoices against existing education credits."""
import asyncio
from psycopg.rows import dict_row
from ..db import pool
from .education_stripe_client import invoice_subscription,reference
from .education_membership_billing_service import BillingReview
from .education_membership_billing_worker import transaction,client_factory,refresh_coverage
from ..repositories.education_membership_billing_operations import lock_relation
from datetime import datetime,timezone


async def reconcile_verified_invoice_event(event,*,db_pool=pool,make_client=client_factory):
    if event.get('type') not in ('invoice.paid','invoice.payment_succeeded'):return False
    invoice=(event.get('data') or {}).get('object') or {}
    if invoice.get('status')!='paid' or not invoice.get('amount_paid'):return False
    if type(event.get('livemode')) is not bool or invoice.get('livemode')!=event['livemode']:
        raise BillingReview('billing_invoice_environment_unknown')
    sub=invoice_subscription(invoice)
    if not sub:return False
    environment='live' if event['livemode'] else 'test'
    async with transaction(db_pool) as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""SELECT r.* FROM app.membership_billing_registry r
                WHERE r.provider='stripe' AND r.environment=%s AND r.provider_subscription_id=%s AND r.state<>'closed'
                  AND EXISTS(SELECT 1 FROM app.education_membership_credits c WHERE c.user_id=r.user_id)""",(environment,sub))
            row=await cur.fetchone()
            if row is None:return False
            relation=dict(row)
    if reference(invoice.get('customer'))!=relation['provider_customer_id']:raise BillingReview('billing_invoice_customer_mismatch')
    client=await asyncio.to_thread(make_client)
    if client.environment!=environment:raise BillingReview('billing_invoice_environment_mismatch')
    snapshot=await asyncio.to_thread(client.snapshot,sub)
    if not any(i.get('id')==invoice.get('id') and i.get('status')=='paid' for i in snapshot['invoices']):
        raise BillingReview('billing_invoice_not_yet_verified')
    async with transaction(db_pool) as conn:
        relation=await lock_relation(conn,relation['id'],str(relation['user_id']))
        await refresh_coverage(conn,relation,snapshot,datetime.now(timezone.utc))
    return True
