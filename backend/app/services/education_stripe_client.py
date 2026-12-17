"""Synchronous provider boundary; callers run it outside database transactions."""
from dataclasses import dataclass
from typing import Mapping
import stripe
from .. import stripe_account_guard
from ..stripe_client_facade import plain

API_VERSION='2026-09-30.endive'


@dataclass(frozen=True)
class Evidence:
    data: dict
    request_id: str | None
    api_version: str=API_VERSION


def evidence(response):
    last=getattr(response,'last_response',None)
    return Evidence(plain(response),getattr(last,'request_id',None))


def reference(value):
    return value.get('id') if isinstance(value,Mapping) else value


def invoice_subscription(invoice):
    legacy=reference(invoice.get('subscription'))
    parent=invoice.get('parent') or {}
    current=reference((parent.get('subscription_details') or {}).get('subscription'))
    if legacy and current and legacy!=current: raise ValueError('Contradictory invoice subscription')
    return current or legacy


def subscription_period(subscription):
    items=(subscription.get('items') or {}).get('data') or []
    if len(items)!=1: raise ValueError('Ambiguous subscription items')
    item=items[0]
    return (item.get('current_period_start',subscription.get('current_period_start')),
            item.get('current_period_end',subscription.get('current_period_end')))


class EducationStripeClient:
    def __init__(self,context,*,http_client=None):
        stripe_account_guard.ensure_expected_account(context)
        self.environment=context.mode.value
        self.client=stripe.StripeClient(context.secret_key,stripe_version=API_VERSION,
                                       max_network_retries=0,http_client=http_client)

    def subscription(self,subscription_id):
        return evidence(self.client.v1.subscriptions.retrieve(subscription_id))

    def subscriptions(self,customer_id):
        result=[]
        for item in self.client.v1.subscriptions.list({'customer':customer_id,'status':'all','limit':100}).auto_paging_iter():
            if len(result)>=1000:raise ValueError('Subscription inventory requires reconciliation')
            result.append(plain(item))
        return result

    def invoices(self,subscription_id):
        result=[]
        for item in self.client.v1.invoices.list({'subscription':subscription_id,'limit':100}).auto_paging_iter():
            invoice=plain(item)
            if len(result)>=1000: raise ValueError('Invoice inventory requires manual reconciliation')
            lines=invoice.get('lines') or {}
            if lines.get('has_more'):
                invoice['lines']={'data':[plain(line) for line in
                    self.client.v1.invoices.list_lines(invoice['id'],{'limit':100}).auto_paging_iter()], 'has_more':False}
            result.append(invoice)
        return result

    def snapshot(self,subscription_id):
        sub=self.subscription(subscription_id)
        return {'subscription':sub.data,'request_id':sub.request_id,'api_version':sub.api_version,
                'invoices':self.invoices(subscription_id)}

    def update(self,subscription_id,parameters,idempotency_key):
        # The payload and key come from the immutable outbox, never the caller's
        # current catalogue or a newly recomputed retry parameter dictionary.
        return evidence(self.client.v1.subscriptions.update(subscription_id,parameters,
            options={'idempotency_key':idempotency_key}))

    def checkout_create(self,parameters,idempotency_key):
        return evidence(self.client.v1.checkout.sessions.create(parameters,options={'idempotency_key':idempotency_key}))

    def checkout_retrieve(self,session_id):
        return evidence(self.client.v1.checkout.sessions.retrieve(session_id))

    def checkouts_for_payment_intent(self, payment_intent_id):
        page = self.client.v1.checkout.sessions.list(
            {"payment_intent": payment_intent_id, "limit": 2}
        )
        if page.has_more:
            raise ValueError("Ambiguous Checkout Session for payment intent")
        return [plain(session) for session in page.data]

    def checkout_expire(self,session_id,idempotency_key):
        return evidence(self.client.v1.checkout.sessions.expire(session_id,options={'idempotency_key':idempotency_key}))

    def payment_intent(self,payment_intent_id):
        return evidence(self.client.v1.payment_intents.retrieve(payment_intent_id))

    def refund_snapshot(self,charge_id):
        charge=self.client.v1.charges.retrieve(charge_id)
        refunds=[]
        for refund in self.client.v1.refunds.list({'charge':charge_id,'limit':100}).auto_paging_iter():
            if len(refunds)>=1000: raise ValueError('Refund inventory requires reconciliation')
            refunds.append(plain(refund))
        return {'charge':plain(charge),'refunds':refunds,'request_id':getattr(charge.last_response,'request_id',None),
                'api_version':API_VERSION,'environment':self.environment}
