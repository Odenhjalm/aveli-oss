"""Purchased education time is independent of subscription collection state."""
from datetime import datetime,timezone
from psycopg.rows import dict_row
from ..repositories import education_membership_credits as credits
from ..repositories import education_billing_followups as followups
from .education_membership_terms import project_credit_periods,MembershipGrant


async def projection(conn,user_id,*,now=None):
    now=now or datetime.now(timezone.utc)
    entries=await credits.journal(conn,user_id)
    paid=await credits.paid_coverage(conn,user_id)
    included=await followups.included_coverage(conn,user_id)
    periods=project_credit_periods(entries,verified_paid_periods=paid,verified_included_periods=included)
    # Each credit was appended to continuous verified coverage at fulfillment.
    # Reversals remove only the remaining source and replay later credits.
    active=[p for credit_id,p in periods.items() if p.end>max(now,p.start) and any(
        isinstance(g,MembershipGrant) and g.id==credit_id and g.training_start<=now for g in entries)]
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT * FROM app.membership_billing_registry WHERE user_id=%s AND state<>'closed'",(user_id,))
        relation=await cur.fetchone()
    return {'entries':entries,'periods':periods,'active_end':max((p.end for p in active),default=None),
            'relation':dict(relation) if relation else None}


async def protect_write(conn,user_id,existing,values,*,now=None):
    """Merge the still-owned credit floor even when another source is revoked."""
    if not (existing or {}).get('education_credit_recorded'): return values
    now=now or datetime.now(timezone.utc);state=await projection(conn,user_id,now=now)
    end=state['active_end']
    if end is None:return values
    relation=state['relation'];result=dict(values)
    current_sub=(existing or {}).get('provider_subscription_id');incoming_sub=result.get('provider_subscription_id')
    if current_sub and incoming_sub and current_sub!=incoming_sub:
        from .membership_billing_registry_service import BillingRelationError
        raise BillingRelationError('billing_identity_unresolved')
    unlimited=(result['status']=='active' and result['expires_at'] is None and
        result['source'] in ('coupon','referral','invitation','teacher_manual_grant'))
    if not unlimited:
        result['expires_at']=max(result['expires_at'],end) if result['expires_at'] else end
        if result['source']=='free':result['source']='purchase'
        if result['status'] not in ('active','canceled','past_due'):result['status']='active'
    if relation and relation['cancel_intent']:
        result['status']='canceled'
        result['canceled_at']=result.get('canceled_at') or existing.get('canceled_at') or relation['last_observed_at'] or now
    elif result.get('canceled_at') or existing.get('canceled_at'):
        result['status']='canceled';result['canceled_at']=result.get('canceled_at') or existing['canceled_at']
    # Removing a provider field during gift cleanup must not erase the one
    # canonical paid relation or enable a second subscription.
    for key in ('provider','provider_customer_id','provider_subscription_id'):
        if existing.get(key) and result.get(key) is None:result[key]=existing[key]
    return result


async def timeline(conn,user_id,membership,*,now=None):
    now=now or datetime.now(timezone.utc)
    state=await projection(conn,user_id,now=now);relation=state['relation']
    payload={'education_membership':True,'access_ends_at':membership.get('expires_at'),
        'membership_credit_end':state['active_end'],'next_billing_at':None,
        'billing_confirmed_at':None,'can_reactivate':False,'can_purchase':False,
        'can_cancel_at_period_end':False,'recovery_action':None}
    followup=await followups.summary_for_user(conn,user_id)
    if followup['pending'] and (followup['unbound'] or relation is None or relation['state'] in ('pending','unknown','manual_review')):
        payload.update(billing_status='requires_review' if followup['requires_review'] else 'pending',
            future_billing_state='unknown',recovery_action='contact_support' if followup['requires_review'] else None,
            message='Din utbildning och medlemstid är tillgängliga. Vi kontrollerar din tidigare medlemsdebitering.')
    elif relation is None:
        if membership.get('provider_subscription_id') and not followup['verified_no_recurring']:
            payload.update(billing_status='requires_review',future_billing_state='unknown',recovery_action='contact_support',
                message='Din utbildning och medlemstid är tillgängliga. Nästa debitering behöver kontrolleras.')
        elif membership.get('provider_subscription_id'):
            payload.update(billing_status='canceled',future_billing_state='no_more_billing',
                message='Ingen fortsatt debitering är planerad. Den köpta medlemstiden finns kvar.')
        else:
            payload.update(billing_status='not_applicable',future_billing_state='none',
                message='Medlemskapet ingår i utbildningen. Inget löpande abonnemang har startats.')
    elif relation['cancel_intent'] or relation['state']=='cancel_pending':
        payload.update(billing_status='canceled',future_billing_state='no_more_billing',
            message='Din uppsägning gäller. Den köpta medlemstiden finns kvar.')
    elif relation['state']=='manual_review':
        payload.update(billing_status='requires_review',future_billing_state='unknown',recovery_action='contact_support',
            message='Din utbildning och medlemstid är tillgängliga. Nästa debitering behöver kontrolleras.')
    elif relation['desired_version']>relation['confirmed_version'] or not relation['provider_confirmed_renewal_at']:
        payload.update(billing_status='pending',future_billing_state='unknown',
            message='Din utbildning och medlemstid är tillgängliga. Vi bekräftar flytten av nästa debitering.')
    else:
        # The registry confirms the original deferral. It is not a rolling billing date.
        next_at=confirmed_at=None
        if relation['state'] in ('active','trialing'):
            if relation['provider_confirmed_renewal_at']>now:
                next_at,confirmed_at=relation['provider_confirmed_renewal_at'],relation['last_observed_at']
            elif period:=await credits.current_renewed_period(conn,relation,now=now):
                next_at,confirmed_at=period['period_end'],period['verified_at']
        if next_at:
            payload.update(billing_status='confirmed',future_billing_state='renews',
                next_billing_at=next_at,billing_confirmed_at=confirmed_at,
                message='Din utbildning och medlemstid är tillgängliga. Nästa debitering är bekräftad.')
        else:
            payload.update(billing_status='pending',
                future_billing_state='payment_problem' if relation['state']=='past_due' else 'unknown',
                message='Nästa debiteringsdatum är ännu inte bekräftat.')
    if relation and relation['provider']=='stripe' and relation['state'] in ('active','trialing','past_due','paused') and not relation['cancel_intent']:
        payload['can_cancel_at_period_end']=True
    return payload
