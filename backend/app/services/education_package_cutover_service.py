"""Exact-catalog operator cutover; no schema or accepted-order rewrites.

Freeze, drain, apply and prepare are distinct resumable steps. Read-only plans
never invoke a payment mutation. Durable markers use the existing billing audit
ledger under the catalogue row lock, rather than inventing a new schema store.
"""
import asyncio
import hashlib
from datetime import datetime, timezone
from psycopg.rows import dict_row
from ..config import settings
from ..repositories import membership_support, orders, checkout_attempts
from .special_offer_commerce_terms_service import canonical_json_bytes
from .education_membership_billing_worker import transaction
from .education_stripe_client import reference


class CutoverError(RuntimeError): pass

def digest(value): return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


async def rows(conn,query,params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query,params);return [dict(r) for r in await cur.fetchall()]
