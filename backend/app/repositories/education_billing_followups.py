from datetime import datetime, timedelta, timezone
from uuid import uuid4
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .membership_support import lock_membership_subject

KEY = 'education_billing_followup'
VERSION = 'education_billing_followup_v1'
OPEN_STATES = ('pending', 'processing', 'manual_review', 'linked')


def timestamp(value):
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        raise ValueError('Follow-up requires an aware timestamp')
    return moment.astimezone(timezone.utc)


def validate(value, order):
    if (not isinstance(value, dict) or value.get('schema_version') != VERSION
        or value.get('order_id') != str(order['id']) or value.get('user_id') != str(order['user_id'])
        or not value.get('credit_id') or value.get('state') not in (*OPEN_STATES, 'complete')
        or type(value.get('revision')) is not int or value['revision'] < 1):
        raise ValueError('Invalid education billing follow-up')
    timestamp(value['created_at']); timestamp(value['available_at'])
    return value


async def create(conn, *, order, credit_id, now, reasons=(), operation=None, relation=None, unresolved_sources=(), coverage_sources=()):
    now = timestamp(now)
    value = dict(schema_version=VERSION, order_id=str(order['id']), user_id=str(order['user_id']),
        credit_id=str(credit_id), state='linked' if operation else 'pending', revision=1,
        created_at=now.isoformat(), updated_at=now.isoformat(), available_at=now.isoformat(),
        attempts=0, reason_codes=sorted(set(reasons)), lease_until=None, lease_token=None,
        relation_id=str(relation['id']) if operation else None,
        operation_id=str(operation['id']) if operation else None,
        desired_version=operation['desired_version'] if operation else None,
        unresolved_coverage_sources=list(unresolved_sources),
        coverage_observations=[{**source,'verified_at':now.isoformat()} for source in coverage_sources])
    async with conn.cursor() as cur:
        await cur.execute("""UPDATE app.orders o SET metadata=metadata || %s,updated_at=now()
            WHERE id=%s AND user_id=%s AND status='paid' AND NOT (metadata ? %s)
            AND EXISTS (SELECT 1 FROM app.education_membership_credits c
                WHERE c.id=%s AND c.order_id=o.id AND c.user_id=o.user_id AND c.kind='grant')""",
            (Jsonb({KEY:value}),order['id'],order['user_id'],KEY,credit_id))
        if cur.rowcount != 1: raise ValueError('Follow-up promise must match one newly fulfilled credit')
    return value


async def due_page(conn, *, now, limit=50, after=None):
    """Oldest order first; scan open work with a stable database-owned key.

    Claim validates metadata dates individually. Neither a malformed date nor
    old work whose retry is in the future may prevent scanning later pages.
    """
    if not 1 <= limit <= 1000: raise ValueError('Invalid follow-up page size')
    after = after or (datetime.min.replace(tzinfo=timezone.utc), '00000000-0000-0000-0000-000000000000')
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT id,user_id,created_at,metadata
            FROM app.orders WHERE status IN ('paid','refunded')
            AND metadata #>> '{education_billing_followup,schema_version}'=%s
            AND metadata #>> '{education_billing_followup,state}' IN ('pending','processing','manual_review','linked')
            AND (created_at,id)>(%s,%s::uuid)
            ORDER BY created_at,id LIMIT %s""",(VERSION,*after,limit))
        return [dict(row) for row in await cur.fetchall()]


async def claim(conn, candidate, *, now):
    await lock_membership_subject(str(candidate['user_id']),conn=conn)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT * FROM app.orders WHERE id=%s AND user_id=%s FOR UPDATE',
            (candidate['id'],candidate['user_id']))
        order=dict(await cur.fetchone())
        value=validate((order.get('metadata') or {}).get(KEY),order)
        if value['state'] not in OPEN_STATES or timestamp(value['available_at'])>now:
            return None
        if value['state']=='processing' and timestamp(value['lease_until'])>now:return None
        value={**value,'previous_state':value.get('previous_state') if value['state']=='processing' else value['state'],
            'state':'processing','revision':value['revision']+1,'attempts':value['attempts']+1,
            'lease_token':str(uuid4()),'lease_until':(now+timedelta(seconds=120)).isoformat(),'updated_at':now.isoformat()}
        await cur.execute('UPDATE app.orders SET metadata=jsonb_set(metadata,%s,%s),updated_at=now() WHERE id=%s',
            ([KEY],Jsonb(value),order['id']))
    order['metadata']={**order['metadata'],KEY:value}
    return order


async def finish(conn, order, *, state, now, reason=None, delay=60, relation=None, operation=None, resolution=None):
    if state not in ('pending','manual_review','linked','complete'):raise ValueError('Invalid follow-up transition')
    value=validate(order['metadata'][KEY],order)
    result={**value,'state':state,'revision':value['revision']+1,'updated_at':now.isoformat(),
        'available_at':(now+timedelta(seconds=delay)).isoformat(),'lease_until':None,'lease_token':None}
    if reason: result['reason_codes']=sorted(set((*value.get('reason_codes',()),reason)))
    if resolution:result['resolution']=resolution
    if relation:result['relation_id']=str(relation['id'])
    if operation:
        result.update(operation_id=str(operation['id']),desired_version=operation['desired_version'])
    async with conn.cursor() as cur:
        await cur.execute("""UPDATE app.orders SET metadata=jsonb_set(metadata,%s,%s),updated_at=now()
            WHERE id=%s AND user_id=%s AND metadata #>> '{education_billing_followup,state}'='processing'
            AND metadata #>> '{education_billing_followup,lease_token}'=%s
            AND (metadata #>> '{education_billing_followup,revision}')::int=%s""",
            ([KEY],Jsonb(result),order['id'],order['user_id'],value['lease_token'],value['revision']))
        return cur.rowcount==1


async def current(conn,order):
    """Fence every mutation after a network read with the exact claimed lease."""
    await lock_membership_subject(str(order['user_id']),conn=conn)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT id,user_id,metadata FROM app.orders WHERE id=%s FOR UPDATE',(order['id'],))
        row=await cur.fetchone()
    if not row:return False
    value=validate(row['metadata'].get(KEY),row);expected=order['metadata'][KEY]
    return value['state']=='processing' and value['lease_token']==expected['lease_token'] and value['revision']==expected['revision']


async def observe_coverage(conn,order,sources,*,now):
    """Append server-verified, source-bound included-coverage observations.

    These attest what the canonical source said; they cannot create a payment
    or credit. A later read cannot backdate verification across a refund.
    """
    if not await current(conn,order):return False
    value=order['metadata'][KEY]
    observations=list(value.get('coverage_observations',()))
    known={(o['source_kind'],o['source_id'],o['evidence_digest']) for o in observations}
    for source in sources:
        key=(source['source_kind'],source['source_id'],source['evidence_digest'])
        if key not in known:
            observations.append({**source,'verified_at':now.isoformat()});known.add(key)
    updated={**value,'coverage_observations':observations}
    async with conn.cursor() as cur:
        await cur.execute('UPDATE app.orders SET metadata=jsonb_set(metadata,%s,%s),updated_at=now() WHERE id=%s',
            ([KEY],Jsonb(updated),order['id']))
    order['metadata'][KEY]=updated
    return True


async def included_coverage(conn,user_id):
    from ..services.education_membership_terms import VerifiedCoveragePeriod
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT metadata->%s AS followup FROM app.orders WHERE user_id=%s
            AND status IN ('paid','refunded') AND metadata ? %s""",(KEY,user_id,KEY))
        rows=await cur.fetchall()
    seen={}
    for row in rows:
        value=row['followup']
        if not isinstance(value,dict) or value.get('schema_version')!=VERSION:continue
        observations=value.get('coverage_observations',())
        if not isinstance(observations,(list,tuple)):continue
        for observation in observations:
            try:
                if observation['source_kind'] not in ('legacy_order','membership_grant'):continue
                key=(observation['source_kind'],observation['source_id'],observation['evidence_digest'])
                period=VerifiedCoveragePeriod(timestamp(observation['period_start']),timestamp(observation['period_end']),timestamp(observation['verified_at']))
                if key not in seen or period.verified_at<seen[key].verified_at:seen[key]=period
            except (KeyError,TypeError,ValueError):continue
    return list(seen.values())


async def alert_page(conn,*,now,limit=100,after=None):
    after = after or (datetime.min.replace(tzinfo=timezone.utc), '00000000-0000-0000-0000-000000000000')
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT id,user_id,created_at,metadata FROM app.orders WHERE status IN ('paid','refunded')
            AND metadata #>> '{education_billing_followup,schema_version}'=%s
            AND metadata #>> '{education_billing_followup,state}' IN ('pending','manual_review','linked')
            AND (created_at,id)>(%s,%s::uuid)
            ORDER BY created_at,id LIMIT %s""",(VERSION,*after,limit))
        return [dict(row) for row in await cur.fetchall()]


async def mark_alert(conn,order,*,now):
    await lock_membership_subject(str(order['user_id']),conn=conn)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT id,user_id,metadata FROM app.orders WHERE id=%s FOR UPDATE',(order['id'],))
        row=await cur.fetchone();value=validate(row['metadata'][KEY],row)
        if value['state'] not in ('pending','manual_review','linked'):return None
        if now-timestamp(value['created_at'])<timedelta(minutes=15):return None
        if value.get('last_alert_at') and now-timestamp(value['last_alert_at'])<timedelta(minutes=15):return None
        incident=now-timestamp(value['created_at'])>=timedelta(hours=24) and not value.get('incident_recorded')
        updated={**value,'last_alert_at':now.isoformat(),'incident_recorded':bool(value.get('incident_recorded') or incident)}
        await cur.execute('UPDATE app.orders SET metadata=jsonb_set(metadata,%s,%s),updated_at=now() WHERE id=%s',
            ([KEY],Jsonb(updated),order['id']))
        return incident


async def summary_for_user(conn,user_id):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT id,user_id,metadata FROM app.orders WHERE user_id=%s
            AND status IN ('paid','refunded') AND metadata ? %s ORDER BY created_at,id""",(user_id,KEY))
        rows=await cur.fetchall()
    values=[];invalid=False
    for row in rows:
        try:values.append(validate(row['metadata'][KEY],row))
        except (KeyError,TypeError,ValueError):invalid=True
    opened=[value for value in values if value['state'] in OPEN_STATES]
    return {'pending':bool(opened) or invalid,'unbound':invalid or any(v['state']!='linked' for v in opened),
        'requires_review':invalid or any(v['state']=='manual_review' or v.get('reason_codes') for v in opened),
        'verified_no_recurring':bool(values) and not opened and not invalid and all(v.get('resolution') in ('no_recurring_subscription','cancellation_preserved') for v in values)}
