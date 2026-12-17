
from __future__ import annotations

from typing import Any

CHECK_NAME = "membership_billing_invariant"
LOG_EVENT_VIOLATION = "MEMBERSHIP_BILLING_INVARIANT_VIOLATION"

_READ_ONLY = "set transaction read only"

A_SQL = """
select count(*)::integer,
       coalesce(md5(string_agg(m.user_id::text, ',' order by m.user_id::text)), '')
  from app.memberships as m
  left join auth.users as u
    on u.id = m.user_id
 where m.source::text = 'purchase'
   and nullif(btrim(coalesce(m.provider_subscription_id, '')), '') is not null
   and m.status::text in ('active', 'past_due')
   and u.id is null
"""

B_SQL = """
with paid_invoice as (
    select p.id,
           o.user_id,
           coalesce(
               p.raw_payload -> 'parent' -> 'subscription_details' ->> 'subscription',
               p.raw_payload ->> 'subscription'
           ) as subscription_id,
           to_timestamp(
               (p.raw_payload -> 'lines' -> 'data' -> 0 -> 'period' ->> 'end')::double precision
           ) as period_end
      from app.payments as p
      join app.orders as o
        on o.id = p.order_id
     where o.order_type::text = 'subscription'
       and o.status::text <> 'refunded'
       and p.status::text = 'paid'
       and p.raw_payload ->> 'object' = 'invoice'
       and (p.raw_payload -> 'lines' -> 'data' -> 0 -> 'period' ->> 'end') ~ '^[0-9]+$'
       and not exists (
           select 1
             from app.payments as r
            where r.order_id = p.order_id
              and r.status::text = 'refunded'
              and r.provider_reference is not distinct from p.provider_reference
       )
)
select count(*)::integer,
       coalesce(md5(string_agg(pi.id::text, ',' order by pi.id::text)), '')
  from paid_invoice as pi
  join app.memberships as m
    on m.user_id = pi.user_id
   and m.provider_subscription_id = pi.subscription_id
 where pi.period_end > now()
   and m.expires_at is not null
   and pi.period_end > m.expires_at + interval '1 hour'
"""


def build_report(*, a_row: tuple[Any, ...], b_row: tuple[Any, ...]) -> dict[str, Any]:
    """Summarize the query results using counts and MD5 digests only."""
    a_count = int(a_row[0] or 0)
    b_count = int(b_row[0] or 0)
    checks = [
        {
            "id": "A",
            "question": "köpta, dragbara medlemskap med prenumeration på konton "
            "utan auth.users-rad",
            "ok": a_count == 0,
            "count": a_count,
            "md5": str(a_row[1] or ""),
            "expected": "0",
        },
        {
            "id": "B",
            "question": "betalda fakturor vars period slutar efter medlemskapets "
            "expires_at",
            "ok": b_count == 0,
            "count": b_count,
            "md5": str(b_row[1] or ""),
            "expected": "0",
        },
    ]
    return {
        "check": CHECK_NAME,
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
    }


def log_fields(report: dict[str, Any]) -> dict[str, Any]:
    """Log counts and digests without record identifiers."""
    fields: dict[str, Any] = {
        "membership_billing_failed_checks": [
            check["id"] for check in report["checks"] if not check["ok"]
        ],
    }
    for check in report["checks"]:
        key = check["id"].lower()
        fields[f"membership_billing_{key}_count"] = check["count"]
        fields[f"membership_billing_{key}_md5"] = check["md5"]
    return fields


async def evaluate_async(conn: Any) -> dict[str, Any]:
    """Run the read queries in a transaction that always rolls back."""
    try:
        async with conn.cursor() as cur:
            await cur.execute(_READ_ONLY)
            await cur.execute(A_SQL)
            a_row = await cur.fetchone()
            await cur.execute(B_SQL)
            b_row = await cur.fetchone()
        from .education_membership_reconciliation_service import database_checks
        education_checks = await database_checks(conn)
    finally:
        await conn.rollback()
    report = build_report(a_row=a_row, b_row=b_row)
    report["checks"].extend(education_checks)
    report["ok"] = all(check["ok"] for check in report["checks"])
    return report


async def evaluate_with_pool(pool: Any) -> dict[str, Any]:
    """Acquire a dedicated connection from the worker pool."""
    async with pool.connection() as conn:
        return await evaluate_async(conn)


__all__ = [
    "A_SQL",
    "B_SQL",
    "CHECK_NAME",
    "LOG_EVENT_VIOLATION",
    "build_report",
    "evaluate_async",
    "evaluate_with_pool",
    "log_fields",
]
