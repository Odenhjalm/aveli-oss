"""Durable, immutable billing work. Provider mutations run after commit."""
import hashlib
from uuid import uuid4
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from ..services.education_membership_terms import billing_target_at
from ..services.special_offer_commerce_terms_service import canonical_json_bytes
from .membership_support import lock_membership_subject


async def lock_relation(conn,relation_id,user_id):
    await lock_membership_subject(str(user_id),conn=conn)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute('SELECT * FROM app.membership_billing_registry WHERE id=%s AND user_id=%s FOR UPDATE',(relation_id,user_id))
        row=await cur.fetchone()
        if row is None: raise ValueError('Billing relation missing')
        return dict(row)


async def claim(conn,now):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""SELECT o.id,o.user_id,o.relation_id FROM app.education_membership_billing_operations o
            WHERE ((o.state IN ('pending','provider_confirmation_pending') AND o.available_at<=%s)
                OR (o.state='processing' AND o.lease_until<=%s))
            AND NOT EXISTS (SELECT 1 FROM app.education_membership_billing_operations older
                WHERE older.relation_id=o.relation_id AND older.desired_version<o.desired_version
                AND (older.state IN ('processing','provider_confirmation_pending','manual_review')
                    OR (older.state='pending' AND older.attempts>0)))
            ORDER BY o.created_at,o.id LIMIT 1""",(now,now))
        candidate=await cur.fetchone()
        if not candidate: return None
    relation=await lock_relation(conn,candidate['relation_id'],candidate['user_id'])
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""UPDATE app.education_membership_billing_operations SET state='processing',
            lease_until=%s+interval '120 seconds',claimed_version=desired_version,attempts=attempts+1,updated_at=%s
            WHERE id=%s AND ((state IN ('pending','provider_confirmation_pending') AND available_at<=%s)
                OR (state='processing' AND lease_until<=%s)) RETURNING *""",(now,now,candidate['id'],now,now))
        row=await cur.fetchone()
        return (dict(row),relation) if row else None


async def materialize(conn,*,coordinator,relation,plan,now):
    operation_id=str(uuid4());version=relation['desired_version']
    payload={**coordinator['payload'],'operation_kind':plan['kind'],'parameters':plan['parameters'],
        'identity':plan['identity'],'existing_debt':plan['existing_debt'],'provider_before':plan['provider_before']}
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""INSERT INTO app.education_membership_billing_operations
            (id,relation_id,user_id,desired_version,operation_kind,state,payload_version,payload,payload_hash,idempotency_key,available_at)
            VALUES (%s,%s,%s,%s,%s,'pending','education_billing_v1',%s,%s,%s,%s)
            ON CONFLICT (relation_id,desired_version,operation_kind) DO NOTHING RETURNING *""",
            (operation_id,relation['id'],relation['user_id'],version,plan['kind'],Jsonb(payload),
                hashlib.sha256(canonical_json_bytes(payload)).hexdigest(),f'epv3:{operation_id}:{version}',now))
        row=await cur.fetchone()
        if row: return dict(row)
        await cur.execute('SELECT * FROM app.education_membership_billing_operations WHERE relation_id=%s AND desired_version=%s AND operation_kind=%s',
            (relation['id'],version,plan['kind']))
        existing=dict(await cur.fetchone())
        if existing['payload']!=payload: raise ValueError('Immutable billing operation conflict')
        return existing


async def finish_operation(conn,operation,*,state,now,observed=None,error_code=None,available_at=None,request_id=None):
    async with conn.cursor() as cur:
        await cur.execute("""UPDATE app.education_membership_billing_operations SET state=%s,lease_until=NULL,
            updated_at=%s,observed_result=%s,error_code=%s,available_at=COALESCE(%s,available_at),
            provider_request_id=COALESCE(%s,provider_request_id),confirmed_at=CASE WHEN %s='confirmed' THEN %s ELSE NULL END
            WHERE id=%s AND state='processing' AND lease_until=%s""",
            (state,now,Jsonb(observed) if observed is not None else None,error_code,available_at,request_id,state,now,operation['id'],operation['lease_until']))
        return cur.rowcount==1


async def enqueue_credit_change(conn,*,relation,user_id,credit_id,entitlement_end,available_at=None):
    if relation is None or relation['state']=='closed' or relation['cancel_intent']:
        return None
    if str(relation['user_id'])!=str(user_id): raise ValueError('Billing relation owner mismatch')
    target=billing_target_at(entitlement_end=entitlement_end,billing_not_before=relation['billing_not_before'])
    version=relation['desired_version']+1;operation_id=str(uuid4())
    payload={'payload_version':'education_billing_v1','relation_id':str(relation['id']),'user_id':str(user_id),
        'provider':relation['provider'],'environment':relation['environment'],'customer_id':relation['provider_customer_id'],
        'subscription_id':relation['provider_subscription_id'],'desired_version':version,'target_at':target.isoformat(),
        'source_credit_id':str(credit_id),'operation_kind':'reconcile_only','parameters':{},
        'cancel_intent':relation['cancel_intent']}
    payload_hash=hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""UPDATE app.membership_billing_registry SET desired_version=%s,desired_renewal_at=%s,
            billing_not_before=GREATEST(billing_not_before,%s),updated_at=now() WHERE id=%s AND desired_version=%s RETURNING id""",
            (version,target,target,relation['id'],relation['desired_version']))
        if await cur.fetchone() is None: raise ValueError('Billing desired version changed')
        # Only never-sent work is superseded. Sent/uncertain operations must
        # first be reconciled by the worker before a later target is applied.
        await cur.execute("""UPDATE app.education_membership_billing_operations SET state='superseded',updated_at=now()
            WHERE relation_id=%s AND desired_version<%s AND state='pending' AND attempts=0""",(relation['id'],version))
        await cur.execute("""INSERT INTO app.education_membership_billing_operations
            (id,relation_id,user_id,desired_version,operation_kind,state,payload_version,payload,payload_hash,idempotency_key,available_at)
            VALUES (%s,%s,%s,%s,'reconcile_only','pending','education_billing_v1',%s,%s,%s,COALESCE(%s,now())) RETURNING *""",
            (operation_id,relation['id'],user_id,version,Jsonb(payload),payload_hash,f'epv3:{operation_id}:{version}',available_at))
        return dict(await cur.fetchone())
