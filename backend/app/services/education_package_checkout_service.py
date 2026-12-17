"""Authenticated web checkout for immutable education-package orders."""
import asyncio
import hashlib
import secrets
import string
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from urllib.parse import urlsplit
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .course_checkout_recovery import recover_before_package_sale
from ..config import settings
from ..repositories import orders,checkout_attempts,acquisition_intents,memberships,membership_support
from ..repositories import membership_billing_registry as registry
from ..repositories import education_membership_credits as credits
from ..schemas.checkout import EducationCheckoutResponse
from . import education_package_purchase_service as purchase
from . import education_package_settlement_service as settlement
from . import special_offer_purchase_quote_service as quotes
from . import special_offer_acquisition_checkout_service as legacy
from . import special_offer_checkout_service as authority
from . import membership_billing_registry_service as admission
from .education_stripe_client import EducationStripeClient,reference
from .education_membership_billing_service import verified_paid_lines,BillingReview
from .education_membership_billing_worker import transaction
from .special_offer_commerce_terms_service import education_commerce_terms,canonical_json_bytes

INTEGRATION='aveli_education_v3_webphase'


def classify_buyer(facts, *, user_id, now, provider_environment):
    """Keep prior membership uncertainty separate from this purchase's identity."""
    if not settlement.has_active_buyer_identity(facts.get("identity"), user_id):
        return "UNRESOLVED"
    buyer_class, _ = legacy.classify_special_offer_buyer_for_fulfillment(
        facts, user_id=user_id, now=now, provider_environment=provider_environment,
    )
    return "MEMBERSHIP_REVIEW" if buyer_class == "UNRESOLVED" else buyer_class


async def synchronize_paid_coverage(db_pool,*,user_id,customer_id,client):
    # Complete provider reads precede all membership/order locks.
    subscriptions=await asyncio.to_thread(client.subscriptions,customer_id)
    async with transaction(db_pool) as conn:
        admitted=await admission.import_verified_customer_subscriptions(user_id=user_id,provider_environment=client.environment,
            customer_id=customer_id,subscriptions=subscriptions,listing_complete=True,conn=conn)
    if not admitted:raise purchase.EducationPurchaseError('billing_relation_conflict')
    async with transaction(db_pool) as conn:
        member=await memberships.get_membership(user_id,conn=conn)
        relation=await registry.open_for_user(conn,user_id)
        subscription_id=(member or {}).get('provider_subscription_id')
        if relation and relation['state'] in ('pending','unknown','manual_review'):
            raise purchase.EducationPurchaseError('billing_relation_conflict')
        if relation and subscription_id and relation['provider_subscription_id']!=subscription_id:
            raise purchase.EducationPurchaseError('billing_identity_unresolved')
        if relation is None and subscription_id:
            relation=await registry.by_subscription(conn,'stripe',client.environment,subscription_id)
        if subscription_id and (not relation or str(relation['user_id'])!=user_id):
            raise purchase.EducationPurchaseError('billing_identity_unresolved')
    if relation is None:return
    if relation['provider']!='stripe' or relation['environment']!=client.environment:
        raise purchase.EducationPurchaseError('billing_relation_conflict')
    snapshot=await asyncio.to_thread(client.snapshot,relation['provider_subscription_id'])
    try:lines=verified_paid_lines(snapshot,relation)
    except BillingReview:
        raise purchase.EducationPurchaseError('billing_identity_unresolved') from None
    async with transaction(db_pool) as conn:
        await membership_support.lock_membership_subject(user_id,conn=conn)
        bound=await registry.by_subscription(conn,'stripe',client.environment,relation['provider_subscription_id'])
        if not bound or bound['id']!=relation['id']:raise purchase.EducationPurchaseError('billing_identity_unresolved')
        now=await membership_support.read_decision_clock(conn=conn)
        for line in lines:
            await credits.record_verified_paid_period(conn,user_id=user_id,relation=bound,verified_at=now,**line)


@recover_before_package_sale(lambda: purchase.EducationPurchaseError("provider_outcome_unknown"))
async def create_checkout(db_pool,*,offer,subject,user,prepared_intent,context,expected_quote_id,channel_context=None,
                          source_authority=None,eligibility_id=None,course_group_id=None,premium_offer_family_binding_id=None,
                          authority_special_offer_id=None):
    if channel_context not in (None,{'version':'education_channel_v1','channel':'web_stripe'}):
        raise purchase.EducationPurchaseError('native_purchase_not_eligible',status_code=403)
    if not settings.education_package_web_sales_enabled:raise purchase.EducationPurchaseError('education_sales_paused')
    if not expected_quote_id:raise purchase.EducationPurchaseError('offer_terms_changed')
    user_id=str(user['id'])
    async with transaction(db_pool) as conn:await settlement._validate_identity(conn,user_id)
    customer_id=await legacy.stripe_customers_service.ensure_customer_id(user)
    client=await asyncio.to_thread(EducationStripeClient,context)
    resumed=await resume_intent_checkout(db_pool,user_id=user_id,subject=subject,
        intent_id=prepared_intent.metadata.get('acquisition_intent_id'),client=client)
    if resumed is not None:return resumed
    recovery_order_id=None
    async with transaction(db_pool) as conn:
        await membership_support.lock_membership_subject(user_id,conn=conn)
        await settlement._validate_identity(conn,user_id)
        await conn.execute('SELECT id FROM app.special_offers WHERE id=%s FOR SHARE',(subject.special_offer_id,))
        current_offer,readiness,courses=await authority._load_checkout_authority(conn,special_offer_id=subject.special_offer_id)
        current=authority._validate_checkout_subject(offer=current_offer,readiness=readiness,course_rows=courses)
        if current!=subject or current_offer.terms_version!='education_package_v3':
            raise purchase.EducationPurchaseError('offer_terms_changed')
        facts=await membership_support.read_special_offer_buyer_facts(user_id,conn=conn)
        now=await membership_support.read_decision_clock(conn=conn)
        buyer_class = classify_buyer(facts, user_id=user_id, now=now, provider_environment=client.environment)
        quote=await quote_for_subject(conn,offer=current_offer,subject=current,user_id=user_id,environment=client.environment)
        if quote['all_courses_owned']:raise purchase.EducationPurchaseError('all_courses_owned')
        if not purchase.matches_seen_quote(quote,expected_quote_id):raise purchase.EducationPurchaseError('offer_terms_changed')
        intro=await legacy._intro_authority_for_checkout(offer_class=current_offer.offer_class,user_id=user_id,
            special_offer_id=current.special_offer_id,source_authority=source_authority,eligibility_id=eligibility_id,
            course_group_id=course_group_id,premium_offer_family_binding_id=premium_offer_family_binding_id,
            authority_special_offer_id=authority_special_offer_id,education_package_v3=True,conn=conn)
        metadata=legacy._checkout_metadata(current,user_id=user_id,stripe_mode=client.environment,
            acquisition_metadata=prepared_intent.metadata,intro_eligibility_metadata=intro.validated.metadata if intro.validated else None)
        intent=await membership_support.get_checkout_acquisition_context(metadata['acquisition_intent_id'],conn=conn)
        if (not intent or str(intent['user_id'])!=user_id or str(intent['offer_id'])!=current.special_offer_id
            or intent['status'] not in ('bound_to_user','checkout_started') or intent['expires_at']<=now):
            raise purchase.EducationPurchaseError('billing_identity_unresolved')
        if legacy._paid_order_awaiting_delivery(facts,user_id=user_id,special_offer_id=current.special_offer_id):
            raise purchase.EducationPurchaseError('provider_outcome_unknown')
        frozen=purchase.build_frozen_terms(quote=quote,commerce_terms=commerce(current_offer,current),
            authorized_acquisition_context=metadata,buyer_class=buyer_class,provider_environment=client.environment)
        try:
            order=await orders.reserve_education_package_order(conn,frozen_terms=frozen,snapshot_courses=current.snapshot_courses,
                special_offer_state_hash=current.state_hash,snapshot_signature=current.snapshot_signature,stripe_customer_id=customer_id)
        except purchase.EducationPurchaseRecovery as recovery:
            recovery_order_id=recovery.order_id
        else:
            terms=await orders.get_education_order_terms(order,conn=conn)
            attempt=await reserve_attempt(conn,order=order,terms=terms,email=legacy._normalized_email(user),title=current_offer.product_title or 'Utbildningspaket')
            await acquisition_intents.bind_education_checkout(conn,intent_id=metadata['acquisition_intent_id'],user_id=user_id,
                special_offer_id=current.special_offer_id,order_id=order['id'],attempt_id=attempt['id'])
    if recovery_order_id is not None:
        # Show the already-owned purchase before any second payable surface.
        # A different product's intent is not rebound to this order.
        return await pending_response(db_pool,order_id=recovery_order_id,user_id=user_id)
    try:
        return await resolve_frozen_checkout(db_pool,order_id=str(order['id']),user_id=user_id,client=client)
    except purchase.EducationPurchaseError as exc:
        if exc.error_code!='provider_outcome_unknown':raise
        # A durable own order exists. Give the UI its authenticated recovery
        # destination even when the provider response was lost, never a new buy.
        return await pending_response(db_pool,order_id=str(order['id']),user_id=user_id)


async def pending_response(db_pool,*,order_id,user_id):
    # A pre-v3 overlapping order has its own existing result projection. Do
    # not invent v3 terms for it or fail by loading nonexistent v3 authority.
    async with transaction(db_pool) as conn:
        await settlement._validate_identity(conn,str(user_id))
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM app.orders WHERE id=%s AND user_id=%s AND order_type='special_offer'",(order_id,user_id))
            saved=await cur.fetchone()
        if saved is not None and 'education_package_terms' not in (saved.get('metadata') or {}):
            if 'special_offer_composition' not in (saved.get('metadata') or {}):
                raise purchase.EducationPurchaseError('provider_outcome_unknown')
            result_url,_=return_urls(saved)
            return EducationCheckoutResponse(kind='pending',order_id=str(saved['id']),
                attempt_id=None,result_url=result_url,price_quote=None)
    order,terms,attempt=await load_owned(db_pool,order_id,user_id)
    parameters=validate_attempt(order,terms,attempt)
    return EducationCheckoutResponse(kind='pending',order_id=str(order['id']),attempt_id=str(attempt['id']),
        session_id=attempt.get('stripe_checkout_id'),result_url=parameters['success_url'],
        price_quote=purchase.public_education_quote(terms['frozen_terms']['accepted_quote']))


async def resume_intent_checkout(db_pool,*,user_id,subject,intent_id,client):
    """Recover the owned economic purchase before reserving another attempt.

    In particular, an expiry webhook closes the attempt, not proof of all
    payment outcomes. Provider readback must cancel the old order before the
    same intent may bind to a replacement.
    """
    if not intent_id:return None
    async with transaction(db_pool) as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""SELECT o.* FROM app.acquisition_intents i
                JOIN app.orders o ON o.id=i.order_id
                WHERE i.id=%s AND i.user_id=%s AND i.offer_id=%s
                  AND o.user_id=%s AND o.special_offer_id=i.offer_id
                  AND o.order_type='special_offer'""",
                (intent_id,user_id,subject.special_offer_id,user_id))
            order=await cur.fetchone()
    if not order or order['status'] in ('canceled','refunded'):return None
    if (order.get('metadata') or {}).get('education_package_terms',{}).get('terms_version')!='education_package_v3':
        raise purchase.EducationPurchaseError('provider_outcome_unknown')
    try:
        return await resolve_frozen_checkout(db_pool,order_id=str(order['id']),user_id=user_id,client=client)
    except purchase.EducationPurchaseError as exc:
        if exc.error_code=='offer_terms_changed':return None
        if exc.error_code=='provider_outcome_unknown':
            return await pending_response(db_pool,order_id=str(order['id']),user_id=user_id)
        raise


def commerce(offer,subject):
    return education_commerce_terms(special_offer_id=subject.special_offer_id,teacher_id=subject.teacher_id,
        price_amount_cents=subject.amount_cents,price_currency=subject.currency,
        ordered_course_ids=[r['course_id'] for r in subject.snapshot_courses],
        education_duration_months=offer.education_duration_months,included_membership_months=offer.included_membership_months,
        offer_class=offer.offer_class,course_group_id=offer.course_group_id,generation_ordinal=offer.generation_ordinal)


async def quote_for_subject(conn,*,offer,subject,user_id,environment):
    old=await quotes.read_special_offer_purchase_quote(user_id=user_id,special_offer_id=subject.special_offer_id,
        package_amount_cents=subject.amount_cents,currency=subject.currency,courses=subject.snapshot_courses,
        included_membership_days=0,provider_environment=environment,conn=conn)
    # Keep the existing frozen format readable, but do not bind a new price
    # promise to mutable state of an older recurring collection relationship.
    return purchase.build_education_quote(legacy_quote=old,commerce_terms=commerce(offer,subject))


def return_urls(order):
    base=(settings.frontend_base_url or '').rstrip('/')
    parts=urlsplit(base)
    if parts.scheme!='https' or not parts.netloc or parts.username or parts.password or parts.query or parts.fragment:
        raise purchase.EducationPurchaseError('billing_identity_unresolved')
    result=f"{base}/#/checkout/return?special_offer_order_id={order['id']}"
    cancel=f"{base}/#/offers/{order['special_offer_id']}?checkout=canceled&special_offer_order_id={order['id']}"
    return result,cancel


def request_key(order_id,attempt_id):return f'education-v3:{order_id}:{attempt_id}'


def request_digest(parameters):return hashlib.sha256(canonical_json_bytes(parameters)).hexdigest()


async def reserve_attempt(conn,*,order,terms,email,title):
    attempt=await checkout_attempts.get_attempt_by_order_id(order['id'],conn=conn)
    if attempt is not None:
        validate_attempt(order,terms,attempt)
        return attempt
    attempt_id=str(uuid4());key=request_key(order['id'],attempt_id);result_url,cancel_url=return_urls(order)
    parameters=purchase.checkout_parameters(order=order,frozen_terms=terms['frozen_terms'],customer_id=order['stripe_customer_id'],
        attempt_id=attempt_id,integration_identifier='aveli_education_v3_'+''.join(secrets.choice(string.ascii_lowercase) for _ in range(8)),
        success_url=result_url,cancel_url=cancel_url,title=title)
    attempt=await checkout_attempts.create_attempt(attempt_id=attempt_id,user_id=order['user_id'],email=email,
        product_key='special_offer:'+str(order['special_offer_id']),interval='month',runtime_channel=checkout_attempts.SPECIAL_OFFER_RUNTIME_CHANNEL,
        stripe_customer_id=order['stripe_customer_id'],provider_idempotency_key_hash=hashlib.sha256(key.encode()).hexdigest(),
        metadata={'stripe_mode':terms['frozen_terms']['provider_environment'],'terms_version':'education_package_v3',
            'education_checkout_request':parameters,'education_checkout_request_hash':request_digest(parameters)},conn=conn)
    return await checkout_attempts.attach_order(attempt_id=attempt_id,order_id=order['id'],conn=conn)


def validate_attempt(order,terms,attempt):
    metadata=attempt.get('metadata') or {};parameters=metadata.get('education_checkout_request') or {}
    expected=purchase.checkout_parameters(order=order,frozen_terms=terms['frozen_terms'],customer_id=order['stripe_customer_id'],
        attempt_id=str(attempt['id']),integration_identifier=parameters.get('integration_identifier',''),success_url=parameters.get('success_url',''),
        cancel_url=parameters.get('cancel_url',''),title=((parameters.get('line_items') or [{}])[0].get('price_data') or {}).get('product_data',{}).get('name',''))
    if (str(attempt['user_id'])!=str(order['user_id']) or str(attempt['order_id'])!=str(order['id'])
        or attempt['runtime_channel']!=checkout_attempts.SPECIAL_OFFER_RUNTIME_CHANNEL
        or attempt['product_key']!='special_offer:'+str(order['special_offer_id'])
        or attempt['stripe_customer_id']!=order['stripe_customer_id'] or parameters!=expected
        or metadata.get('education_checkout_request_hash')!=request_digest(parameters)
        or attempt['provider_idempotency_key_hash']!=hashlib.sha256(request_key(order['id'],attempt['id']).encode()).hexdigest()):
        raise purchase.EducationPurchaseError('billing_identity_unresolved')
    return parameters


def validate_session(order,terms,attempt,session):
    parameters=validate_attempt(order,terms,attempt)
    if (session.get('object')!='checkout.session' or not str(session.get('id','')).startswith('cs_')
        or session.get('mode')!='payment' or session.get('ui_mode')!='hosted_page'
        or type(session.get('livemode')) is not bool or session['livemode']!=(terms['frozen_terms']['provider_environment']=='live')
        or reference(session.get('customer'))!=order['stripe_customer_id']
        or session.get('subscription') is not None or session.get('client_reference_id')!=str(order['id'])
        or session.get('metadata')!=parameters['metadata']
        or type(session.get('amount_total')) is not int or session.get('amount_total')!=order['amount_cents'] or session.get('currency')!=order['currency']
        or type(session.get('created')) is not int
        or attempt.get('stripe_checkout_id') not in (None,session['id'])
        or order.get('stripe_checkout_id') not in (None,session['id'])):
        raise purchase.EducationPurchaseError('billing_identity_unresolved')
    if session.get('status') not in ('open','complete','expired'):
        raise purchase.EducationPurchaseError('provider_outcome_unknown')
    if session['status']=='open':
        url=urlsplit(session.get('url') or '')
        if url.scheme!='https' or url.hostname!='checkout.stripe.com' or url.username or url.password:
            raise purchase.EducationPurchaseError('billing_identity_unresolved')
        if type(session.get('expires_at')) is not int or session['expires_at']<=session['created']:
            raise purchase.EducationPurchaseError('provider_outcome_unknown')
    return parameters


async def expired_payment_proven(client,session,order,parameters):
    if session.get('payment_status') not in ('unpaid','no_payment_required'):return False
    payment_id=reference(session.get('payment_intent'))
    if not payment_id:return True
    payment=(await asyncio.to_thread(client.payment_intent,payment_id)).data
    return (payment.get('id')==payment_id and payment.get('object')=='payment_intent'
        and payment.get('status')=='canceled' and payment.get('amount_received')==0
        and reference(payment.get('customer'))==order['stripe_customer_id']
        and payment.get('currency')==order['currency'] and payment.get('amount')==order['amount_cents']
        and type(payment.get('livemode')) is bool and payment['livemode']==session['livemode']
        and payment.get('metadata')==parameters['metadata'])


async def load_owned(db_pool,order_id,user_id):
    async with transaction(db_pool) as conn:
        await settlement._validate_identity(conn,str(user_id))
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute('SELECT * FROM app.orders WHERE id=%s AND user_id=%s',(order_id,user_id))
            row=await cur.fetchone()
        if row is None:
            from .special_offer_result_service import ResultNotFound
            raise ResultNotFound('Paketköpet kunde inte hittas.')
        order=dict(row);terms=await orders.get_education_order_terms(order,conn=conn)
        if order['status']=='pending':await validate_order_customer(conn,order)
        attempt=await checkout_attempts.get_attempt_by_order_id(order_id,conn=conn)
        if not attempt:raise purchase.EducationPurchaseError('provider_outcome_unknown')
        validate_attempt(order,terms,attempt)
    return order,terms,attempt


async def validate_order_customer(conn,order):
    """Verify this payment's customer, independently of older membership IDs."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT user_id,customer_id FROM app.stripe_customers WHERE user_id=%s OR customer_id=%s',
            (order['user_id'],order['stripe_customer_id']))
        owners=await cur.fetchall()
    if (len(owners)!=1 or str(owners[0]['user_id'])!=str(order['user_id'])
        or owners[0]['customer_id']!=order['stripe_customer_id']):
        raise purchase.EducationPurchaseError('checkout_identity_unresolved')


def response(order,terms,attempt,*,session=None,completed=False):
    parameters=validate_attempt(order,terms,attempt)
    return EducationCheckoutResponse(kind='completed' if completed else 'hosted',order_id=str(order['id']),attempt_id=str(attempt['id']),
        session_id=session['id'] if session else attempt.get('stripe_checkout_id'),
        checkout_url=None if completed else session['url'],result_url=parameters['success_url'],
        price_quote=purchase.public_education_quote(terms['frozen_terms']['accepted_quote']))


async def resolve_frozen_checkout(db_pool,*,order_id,user_id,client,allow_create=True):
    order,terms,attempt=await load_owned(db_pool,order_id,user_id)
    if client.environment!=terms['frozen_terms']['provider_environment']:
        raise purchase.EducationPurchaseError('billing_identity_unresolved')
    if order['status']=='paid' and (order.get('metadata') or {}).get('education_fulfillment'):
        return response(order,terms,attempt,completed=True)
    if order['status']!='pending':raise purchase.EducationPurchaseError('provider_outcome_unknown')
    if order['amount_cents']==0:
        async with transaction(db_pool) as conn:
            await settlement.settle_education_checkout(order_id=str(order['id']),user_id=str(user_id),
                no_cost_attempt_id=str(attempt['id']),conn=conn)
            await checkout_attempts.mark_attempt_settlement_pending(attempt_id=attempt['id'],conn=conn)
            await checkout_attempts.mark_attempt_paid_applied(attempt_id=attempt['id'],conn=conn)
        return response(order,terms,attempt,completed=True)
    parameters=validate_attempt(order,terms,attempt)
    session_id=attempt.get('stripe_checkout_id') or order.get('stripe_checkout_id')
    if not session_id:
        now=datetime.now(timezone.utc)
        deadline=terms['frozen_terms']['authorized_acquisition_context'].get('eligibility_ends_at')
        expired_window=deadline and now>=datetime.fromisoformat(deadline.replace('Z','+00:00'))
        if not allow_create or attempt['created_at']+timedelta(hours=23)<=now or expired_window:
            raise purchase.EducationPurchaseError('provider_outcome_unknown')
        if attempt['state'] not in ('creating','creation_unknown'):
            raise purchase.EducationPurchaseError('provider_outcome_unknown')
    try:
        evidence=await asyncio.to_thread(client.checkout_retrieve,session_id) if session_id else await asyncio.to_thread(
            client.checkout_create,parameters,request_key(order['id'],attempt['id']))
        session=evidence.data
        validate_session(order,terms,attempt,session)
        deadline=terms['frozen_terms']['authorized_acquisition_context'].get('eligibility_ends_at')
        if deadline and session['created']>=datetime.fromisoformat(deadline.replace('Z','+00:00')).timestamp():
            if session['status']=='open':
                session=(await asyncio.to_thread(client.checkout_expire,session['id'],request_key(order['id'],attempt['id'])+':late-expire')).data
                validate_session(order,terms,attempt,session)
            if session['status']!='expired':raise purchase.EducationPurchaseError('provider_outcome_unknown')
        expired_proven=session['status']=='expired' and await expired_payment_proven(client,session,order,parameters)
    except Exception:
        if not session_id:
            async with transaction(db_pool) as conn:
                await checkout_attempts.mark_attempt_creation_unknown(attempt_id=attempt['id'],error_code='education_provider_outcome_unknown',
                    expected_states=('creating','creation_unknown'),conn=conn)
        raise purchase.EducationPurchaseError('provider_outcome_unknown') from None
    async with transaction(db_pool) as conn:
        await membership_support.lock_membership_subject(str(user_id),conn=conn)
        current=await orders.get_education_order_for_update(order_id,conn=conn)
        current_attempt=await checkout_attempts.get_attempt_by_id(attempt['id'],conn=conn)
        if current['status']=='pending':await validate_order_customer(conn,current)
        validate_session(current,terms,current_attempt,session)
        if current['status']=='paid' and (current.get('metadata') or {}).get('education_fulfillment'):
            return response(current,terms,current_attempt,session=session,completed=True)
        if current['status']!='pending':raise purchase.EducationPurchaseError('provider_outcome_unknown')
        await orders.set_order_checkout_reference(order_id=order_id,checkout_id=session['id'],payment_intent=reference(session.get('payment_intent')),
            customer_id=order['stripe_customer_id'],conn=conn)
        if session['status']=='expired':
            if not expired_proven:
                raise purchase.EducationPurchaseError('provider_outcome_unknown')
            await checkout_attempts.mark_attempt_expired(attempt_id=attempt['id'],conn=conn)
            await conn.execute("UPDATE app.orders SET status='canceled',updated_at=now() WHERE id=%s AND status='pending'",(order_id,))
        elif session['status']=='open':
            opened=await checkout_attempts.mark_attempt_open(attempt_id=attempt['id'],stripe_checkout_id=session['id'],
                stripe_customer_id=order['stripe_customer_id'],expires_at=datetime.fromtimestamp(session['expires_at'],timezone.utc),
                provider_created_at=datetime.fromtimestamp(session['created'],timezone.utc),expected_states=('creating','creation_unknown','open'),conn=conn)
            if opened is None:raise purchase.EducationPurchaseError('provider_outcome_unknown')
        else:
            await checkout_attempts.mark_attempt_settlement_pending(attempt_id=attempt['id'],conn=conn)
    if session['status']=='expired':raise purchase.EducationPurchaseError('offer_terms_changed')
    if session['status']=='complete':
        if session.get('payment_status')!='paid':raise purchase.EducationPurchaseError('provider_outcome_unknown')
        # The server's provider read, never the return URL, proves payment.
        async with transaction(db_pool) as conn:
            await settlement.settle_education_checkout(order_id=str(order_id),user_id=str(user_id),session=session,conn=conn)
            await checkout_attempts.mark_attempt_paid_applied(attempt_id=attempt['id'],conn=conn)
        return response(order,terms,attempt,session=session,completed=True)
    return response(order,terms,attempt,session=session)
