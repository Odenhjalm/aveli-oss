"""Append-only education credit journal, under the canonical subject lock."""
from datetime import datetime
from uuid import uuid4
from psycopg.rows import dict_row
from .membership_support import lock_membership_subject
from ..services.education_membership_terms import (
    CoveragePeriod,VerifiedPaidPeriod,MembershipGrant,MembershipReversal,build_membership_grant,project_credit_periods,remaining_reversal_period,
)


def entry(row):
    period=CoveragePeriod(row['credit_start'],row['credit_end'])
    if row['kind']=='grant':
        return MembershipGrant(str(row['id']),str(row['order_id']),row['user_sequence'],row['months'],
            row['training_start'],row['training_end'],row['base_coverage_end'],period)
    return MembershipReversal(str(row['id']),str(row['order_id']),row['user_sequence'],str(row['reversal_of']),row['created_at'],period)


async def journal(conn,user_id):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT * FROM app.education_membership_credits WHERE user_id=%s ORDER BY user_sequence',(user_id,))
        return [entry(dict(r)) for r in await cur.fetchall()]


async def paid_coverage(conn,user_id):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT period_start,period_end,verified_at FROM app.education_membership_paid_periods WHERE user_id=%s ORDER BY period_start',(user_id,))
        return [VerifiedPaidPeriod(r['period_start'],r['period_end'],r['verified_at']) for r in await cur.fetchall()]


async def current_renewed_period(conn,relation,*,now):
    """Settled recurring coverage on this subscription after the education deferral."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT period_end,verified_at FROM app.education_membership_paid_periods
            WHERE relation_id=%s AND user_id=%s AND provider=%s AND environment=%s AND subscription_id=%s
              AND period_start >= %s AND period_start <= %s AND period_end > %s AND verified_at <= %s
            ORDER BY period_start DESC,verified_at DESC,period_end DESC LIMIT 1""",
            (relation['id'],relation['user_id'],relation['provider'],relation['environment'],
             relation['provider_subscription_id'],relation['provider_confirmed_renewal_at'],now,now,now))
        return await cur.fetchone()


async def reverse_remaining(conn,*,user_id,order_id,occurred_at,source_event_id):
    await lock_membership_subject(user_id,conn=conn)
    entries=await journal(conn,user_id)
    grant=next((g for g in entries if isinstance(g,MembershipGrant) and g.order_id==str(order_id)),None)
    if grant is None: raise ValueError('Refund has no original education credit')
    previous=next((g for g in entries if isinstance(g,MembershipReversal) and g.reversal_of==grant.id),None)
    if previous:return previous,False
    from .education_billing_followups import included_coverage
    included=await included_coverage(conn,user_id)
    paid=await paid_coverage(conn,user_id)
    period=remaining_reversal_period(project_credit_periods(entries,verified_paid_periods=paid,verified_included_periods=included)[grant.id],occurred_at)
    reversal=MembershipReversal(str(uuid4()),str(order_id),max(e.sequence for e in entries)+1,grant.id,occurred_at,period)
    async with conn.cursor() as cur:
        await cur.execute("""INSERT INTO app.education_membership_credits
            (id,user_id,order_id,component,kind,user_sequence,credit_start,credit_end,reversal_of,source_event_id,calendar_policy,created_at)
            VALUES (%s,%s,%s,'membership','reversal',%s,%s,%s,%s,%s,'utc_clamp_v1',%s)""",
            (reversal.id,user_id,order_id,reversal.sequence,period.start,period.end,grant.id,source_event_id,occurred_at))
    return reversal,True


async def grant(conn,*,user_id,order_id,months,fulfilled_at,source_event_id,other_verified_coverage=(),gift_card_number=None):
    await lock_membership_subject(user_id,conn=conn)
    entries=await journal(conn,user_id)
    prior=next((e for e in entries if isinstance(e,MembershipGrant) and e.order_id==str(order_id)),None)
    if prior:
        if prior.months!=months: raise ValueError('Existing education grant terms mismatch')
        return prior,False
    from .education_billing_followups import included_coverage
    included=await included_coverage(conn,user_id)
    paid=await paid_coverage(conn,user_id)
    projected=project_credit_periods(entries,verified_paid_periods=paid,verified_included_periods=included)
    credit=build_membership_grant(credit_id=str(uuid4()),order_id=str(order_id),sequence=max((e.sequence for e in entries),default=0)+1,
        months=months,fulfilled_at=fulfilled_at,verified_coverage=[*paid,*included,*other_verified_coverage,*projected.values()])
    extra_column, extra_value, extra_params = (",gift_card_number", ",%s", (gift_card_number,)) if gift_card_number else ("", "", ())
    async with conn.cursor() as cur:
        await cur.execute(f"""INSERT INTO app.education_membership_credits
            (id,user_id,order_id,component,kind,user_sequence,months,training_start,training_end,base_coverage_end,
             credit_start,credit_end,source_event_id,calendar_policy{extra_column})
            VALUES (%s,%s,%s,'membership','grant',%s,%s,%s,%s,%s,%s,%s,%s,'utc_clamp_v1'{extra_value})""",
            (credit.id,user_id,order_id,credit.sequence,credit.months,credit.training_start,credit.training_end,credit.base_coverage_end,
             credit.period.start,credit.period.end,source_event_id,*extra_params))
    return credit,True


async def record_verified_paid_period(conn,*,user_id,relation,invoice_id,invoice_line_id,period_start,period_end,amount_paid_cents,currency,evidence_digest,verified_at):
    if (str(relation['user_id'])!=str(user_id) or relation['provider']!='stripe' or not relation['provider_subscription_id']
        or type(amount_paid_cents) is not int or amount_paid_cents<=0 or currency!='sek'
        or not invoice_id or not invoice_line_id):
        raise ValueError('Invalid verified paid period')
    CoveragePeriod(period_start,period_end)
    if period_end<=period_start: raise ValueError('Empty paid period')
    async with conn.cursor(row_factory=dict_row) as cur:
        values=(user_id,relation['id'],relation['environment'],invoice_id,invoice_line_id,relation['provider_subscription_id'],
                period_start,period_end,amount_paid_cents,currency,evidence_digest,verified_at)
        await cur.execute("""INSERT INTO app.education_membership_paid_periods
            (user_id,relation_id,provider,environment,invoice_id,invoice_line_id,subscription_id,period_start,period_end,
             amount_paid_cents,currency,evidence_digest,verified_at)
            VALUES (%s,%s,'stripe',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (provider,environment,invoice_id,invoice_line_id) DO NOTHING RETURNING *""",values)
        result=await cur.fetchone()
        if result: return dict(result)
        await cur.execute("""SELECT * FROM app.education_membership_paid_periods
            WHERE provider='stripe' AND environment=%s AND invoice_id=%s AND invoice_line_id=%s""",
            (relation['environment'],invoice_id,invoice_line_id))
        result=dict(await cur.fetchone())
        if (str(result['user_id'])!=str(user_id) or str(result['relation_id'])!=str(relation['id'])
            or result['subscription_id']!=relation['provider_subscription_id'] or result['amount_paid_cents']!=amount_paid_cents
            or result['period_start']!=period_start or result['period_end']!=period_end or result['currency']!=currency
            or result['evidence_digest']!=evidence_digest):
            raise ValueError('Paid invoice line evidence collision')
        return result
