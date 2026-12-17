"""Version-pinned StripeClient boundary for established payment flows.

Existing call sites keep their resource names, request options and error types.
They no longer call SDK global resources or inherit a new SDK's API default.
The default below is Stripe 5.5.0's original API version. Explicit endpoint
versions (special offers and ordinary Checkout) remain request-scoped.
"""
from types import SimpleNamespace
import stripe as _sdk

LEGACY_API_VERSION = '2022-11-15'
error = _sdk.error
StripeClient = _sdk.StripeClient


def plain(value):
    if hasattr(value,'to_dict'):
        # SDK16 materializes *_decimal fields as Decimal. Recover their JSON
        # string representation so the established money validators keep the
        # exact wire semantics and never receive binary floats.
        value=value.to_dict(for_json=True)
    elif hasattr(value,'to_dict_recursive'):
        value=value.to_dict_recursive()
    if isinstance(value,dict): return {str(k):plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [plain(v) for v in value]
    return value


class Page(dict):
    def __init__(self,response):
        super().__init__(plain(response));self._response=response

    def auto_paging_iter(self):
        for item in self._response.auto_paging_iter(): yield plain(item)


class Resource:
    def __init__(self,path): self.path=path

    def _request(self,method,*args,**kwargs):
        key=kwargs.pop('api_key')  # Every network call is pinned by account guard.
        version=kwargs.pop('stripe_version',LEGACY_API_VERSION)
        if kwargs.get('headers') or kwargs.get('stripe_account') or kwargs.get('stripe_context'):
            raise ValueError('Unverified Stripe routing override')
        for routing in ('headers','stripe_account','stripe_context'):
            kwargs.pop(routing,None)
        options={k:kwargs.pop(k) for k in ('idempotency_key',) if k in kwargs}
        client=StripeClient(key,stripe_version=version,max_network_retries=0)
        service=client.v1
        for name in self.path.split('.'): service=getattr(service,name)
        response=getattr(service,method)(*args,params=kwargs,options=options)
        return Page(response) if method=='list' else plain(response)

    def create(self,**kwargs): return self._request('create',**kwargs)
    def retrieve(self,*args,**kwargs): return self._request('retrieve',*args,**kwargs)
    def modify(self,*args,**kwargs): return self._request('update',*args,**kwargs)
    def list(self,**kwargs): return self._request('list',**kwargs)
    def cancel(self,*args,**kwargs): return self._request('cancel',*args,**kwargs)
    def expire(self,*args,**kwargs): return self._request('expire',*args,**kwargs)


Customer=Resource('customers')
Product=Resource('products')
Price=Resource('prices')
Subscription=Resource('subscriptions')
Invoice=Resource('invoices')
Refund=Resource('refunds')
Account=Resource('accounts')
AccountLink=Resource('account_links')
checkout=SimpleNamespace(Session=Resource('checkout.sessions'))
billing_portal=SimpleNamespace(Session=Resource('billing_portal.sessions'))


class Webhook:
    @staticmethod
    def construct_event(*args,**kwargs):
        return plain(_sdk.Webhook.construct_event(*args,**kwargs))
