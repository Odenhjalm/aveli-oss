"""One open billing relation per auth subject; caller owns the transaction."""
from typing import Any
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .membership_support import lock_membership_subject


async def open_for_user(conn, user_id: str, *, lock=True) -> dict | None:
    if lock:
        await lock_membership_subject(user_id, conn=conn)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT * FROM app.membership_billing_registry WHERE user_id=%s AND state<>'closed'" +
                          (" FOR UPDATE" if lock else ""), (user_id,))
        row=await cur.fetchone()
        return dict(row) if row else None


async def by_subscription(conn, provider, environment, subscription_id) -> dict | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT * FROM app.membership_billing_registry WHERE provider=%s AND environment=%s AND provider_subscription_id=%s",
                          (provider,environment,subscription_id))
        row=await cur.fetchone()
        return dict(row) if row else None


async def insert(conn, *, user_id, provider, environment, state, customer_id=None, subscription_id=None, fingerprint=None, cancel_intent=False):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""INSERT INTO app.membership_billing_registry
            (user_id,provider,environment,state,provider_customer_id,provider_subscription_id,provider_fingerprint,cancel_intent,last_observed_at,closed_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now(),CASE WHEN %s='closed' THEN now() END) RETURNING *""",
            (user_id,provider,environment,state,customer_id,subscription_id,Jsonb(fingerprint or {}),cancel_intent,state))
        return dict(await cur.fetchone())


async def observe(conn, relation: dict, *, state, subscription_id=None, customer_id=None, fingerprint=None, cancel_intent=False, reason=None):
    # All callers serialize on user first. Provider evidence never changes a
    # desired/confirmed billing version or the paid-coverage floor.
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""UPDATE app.membership_billing_registry SET state=%s,
            provider_subscription_id=COALESCE(%s,provider_subscription_id),
            provider_customer_id=COALESCE(%s,provider_customer_id),
            provider_fingerprint=provider_fingerprint || %s,cancel_intent=%s,
            reconciliation_reason=%s,last_observed_at=now(),updated_at=now(),
            closed_at=CASE WHEN %s='closed' THEN COALESCE(closed_at,now()) END
            WHERE id=%s RETURNING *""",
            (state,subscription_id,customer_id,Jsonb(fingerprint or {}),cancel_intent,reason,state,relation['id']))
        return dict(await cur.fetchone())


async def request_cancel(conn, user_id, subscription_id):
    relation=await open_for_user(conn,user_id)
    if relation and relation['provider']=='stripe' and relation['provider_subscription_id']==subscription_id:
        return await observe(conn,relation,state='cancel_pending',cancel_intent=True)
    return relation
