import json
from urllib.parse import parse_qs
from types import SimpleNamespace
import pytest
import stripe
from app import stripe_client_facade as facade
from app.stripe_mode import StripeContext,StripeMode
from app.services.education_stripe_client import EducationStripeClient,invoice_subscription,subscription_period


class Transport(stripe.HTTPClient):
    name='education-fixture'
    def __init__(self): super().__init__();self.calls=[]
    def request(self,method,url,headers,post_data=None,**kwargs):
        self.calls.append((method,url,headers,parse_qs(post_data or '',keep_blank_values=True)))
        return json.dumps({'id':'sub_fixture','object':'subscription','pause_collection':None,
            'items':{'data':[{'current_period_end':1893456000}]}}),200,{'request-id':'req_fixture'}


def test_atomic_pause_clear_is_one_sdk16_request_with_frozen_key():
    transport=Transport()
    client=EducationStripeClient(StripeContext(secret_key='sk_test_synthetic',secret_source='fixture',mode=StripeMode.test),http_client=transport)
    result=client.update('sub_fixture',{'trial_end':1893456000,'proration_behavior':'none','pause_collection':''},'epv3:fixture:1')
    assert result.data['items']['data'][0]['current_period_end']==1893456000
    assert result.request_id=='req_fixture' and len(transport.calls)==1
    method,url,headers,params=transport.calls[0]
    assert method=='post' and url.endswith('/v1/subscriptions/sub_fixture')
    assert headers['Stripe-Version']=='2026-09-30.endive' and headers['Idempotency-Key']=='epv3:fixture:1'
    assert params=={'trial_end':['1893456000'],'proration_behavior':['none'],'pause_collection':['']}


@pytest.mark.parametrize('version',[None,'2023-08-16','2025-08-27.basil'])
def test_legacy_facade_preserves_explicit_versions_and_plain_nested_response(monkeypatch,version):
    transport=Transport();real=stripe.StripeClient
    monkeypatch.setattr(facade,'StripeClient',lambda key,**kw:real(key,http_client=transport,**kw))
    options={'stripe_version':version} if version else {}
    response=facade.checkout.Session.create(api_key='sk_test_synthetic',mode='payment',idempotency_key='unchanged',**options)
    assert isinstance(response,dict) and isinstance(response['items']['data'][0],dict)
    assert transport.calls[0][2]['Stripe-Version']==(version or '2022-11-15')
    assert transport.calls[0][2]['Idempotency-Key']=='unchanged'


def test_old_and_new_invoice_and_subscription_fields_have_separate_normalization():
    assert invoice_subscription({'subscription':'sub_a'})=='sub_a'
    assert invoice_subscription({'parent':{'subscription_details':{'subscription':'sub_b'}}})=='sub_b'
    with pytest.raises(ValueError): invoice_subscription({'subscription':'sub_a','parent':{'subscription_details':{'subscription':'sub_b'}}})
    assert subscription_period({'items':{'data':[{}]},'current_period_start':1,'current_period_end':2})==(1,2)
    assert subscription_period({'items':{'data':[{'current_period_start':3,'current_period_end':4}]}})==(3,4)
