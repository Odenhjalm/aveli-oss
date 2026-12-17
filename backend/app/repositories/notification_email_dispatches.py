"""Caller-transaction access to the diploma/review email transport protocol.

The slot owns state transitions, clock values, claims and immutable evidence.
These wrappers never commit, open a pool connection or contact a provider.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


PROTOCOL_NAME = "diploma_review_email_v1"
SCOPED_NOTIFICATION_TYPES = ("credential_issued", "assessment_review")

CREDENTIAL_ISSUANCE_NAME_PRESENT_SQL = (
    "\n    nullif(btrim(coalesce(to_jsonb(c)->>'family_name_at_issuance',''),\n"
    "      U&'\\0009\\000A\\000B\\000C\\000D\\001C\\001D"
    '\\001E\\001F\\0020\\0085\\00A0\\1680'
    '\\2000\\2001\\2002\\2003\\2004\\2005\\2006\\2007'
    "\\2008\\2009\\200A\\2028\\2029\\202F\\205F\\3000'),'') is not null\n"
)

CREDENTIAL_EMAIL_SOURCE_PRESENT_SQL = f"""
    (n.type <> 'credential_issued' or exists (
        select 1 from app.credentials c
         where c.id::text=n.payload_json->>'credential_id' and c.user_id=n.user_id
           and {CREDENTIAL_ISSUANCE_NAME_PRESENT_SQL}
    ))
"""

CREDENTIAL_EMAIL_MISSING_SOURCE_SQL = f"""
    select c.id::text as credential_id, null::text as delivery_id
      from app.credentials c
      join app.auth_subjects a on a.user_id=c.user_id
     where c.status='active'::app.credential_status
       and coalesce(to_jsonb(a)->>'deletion_state','active')='active'
       and not ({CREDENTIAL_ISSUANCE_NAME_PRESENT_SQL})
       and not exists (select 1 from app.notifications n
         where n.dedup_key='credential_issued:' || c.id::text)
    union all
    select n.payload_json->>'credential_id' as credential_id,d.id::text as delivery_id
      from app.notifications n join app.notification_deliveries d on d.notification_id=n.id
     where n.type='credential_issued' and d.channel='email' and d.status='pending'
       and not ({CREDENTIAL_EMAIL_SOURCE_PRESENT_SQL})
"""

# Shared with the scheduler and its read-only operations instrument. Keep the
# predicate identical; consumers supply their own ordering/limit or aggregate.
CREDENTIAL_EMAIL_CANDIDATES_SQL = f"""
    select c.id::text as credential_id,
           c.user_id::text as user_id,
           c.issued_at
      from app.credentials as c
      join app.auth_subjects as a
        on a.user_id = c.user_id
       and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
     where c.status = 'active'::app.credential_status
       and {CREDENTIAL_ISSUANCE_NAME_PRESENT_SQL}
       and not exists (
           select 1
             from app.notifications as n
            where n.dedup_key = 'credential_issued:' || c.id::text
       )
"""

_DELIVERY_COLUMNS = """
    d.*, d.id::text as delivery_id, d.notification_id::text as notification_id,
    n.user_id::text as user_id, n.type as notification_type,
    n.payload_json, n.dedup_key, n.created_at as notification_created_at
"""


async def lock_notification_protocol(*, conn: Any) -> dict[str, Any]:
    """The receipt path locks only notification control, before delivery."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select * from app.notification_email_protocol_control "
            "where protocol_name=%s for share",
            (PROTOCOL_NAME,),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("notification_email_control_missing")
    return dict(row)


async def lock_protocol(*, conn: Any) -> dict[str, Any]:
    """Reserve ASMT/CRED/achievement/notification before any source row."""
    async with conn.cursor() as cur:
        await cur.execute("select app.assessment_lock_protocol()")
    return await lock_notification_protocol(conn=conn)


async def list_candidates(
    *, conn: Any, limit: int, after: tuple[datetime, str] | None = None,
    scan_until: datetime | None = None,
) -> list[dict[str, Any]]:
    return await _list_queue(
        conn=conn, limit=limit, after=after, scan_until=scan_until,
        source_admitted=True,
    )


async def list_maintenance(
    *, conn: Any, limit: int, after: tuple[datetime, str] | None = None,
    scan_until: datetime | None = None,
) -> list[dict[str, Any]]:
    """Excluded sources may still need suppression or private-envelope expiry.

    These rows are never delivery candidates. The separate consumer may only
    use existing maintenance transitions and must refuse a new handoff.
    """
    return await _list_queue(
        conn=conn, limit=limit, after=after, scan_until=scan_until,
        source_admitted=False,
    )


async def _list_queue(
    *, conn: Any, limit: int, after: tuple[datetime, str] | None,
    scan_until: datetime | None, source_admitted: bool,
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            with scan as materialized (
                select coalesce(%s::timestamptz,clock_timestamp()) as scan_until
            )
            select {_DELIVERY_COLUMNS},
                   coalesce(d.email_next_attempt_at,d.email_claim_until,n.created_at) as email_candidate_at,
                   scan.scan_until as email_scan_until
              from app.notification_deliveries d
              join app.notifications n on n.id=d.notification_id
              cross join scan
             where d.email_protocol_version=1
               and d.channel='email'
               and n.type=any(%s::text[])
               and d.status='pending'
               and ({CREDENTIAL_EMAIL_SOURCE_PRESENT_SQL}) = %s
               and n.created_at <= scan.scan_until
               and exists (
                   select 1 from app.notification_email_protocol_control
                    where protocol_name=%s and enabled
               )
               and (
                   (d.email_dispatch_state in ('ready','retry_wait')
                    and (d.email_next_attempt_at is null
                         or d.email_next_attempt_at <= scan.scan_until
                         or d.email_retry_until <= scan.scan_until+interval '30 seconds'))
                   or (d.email_dispatch_state='inflight'
                       and d.email_claim_until <= scan.scan_until)
               )
               and (%s::timestamptz is null or
                    (coalesce(d.email_next_attempt_at,d.email_claim_until,n.created_at),d.id)
                    > (%s::timestamptz,%s::uuid))
             order by coalesce(d.email_next_attempt_at,d.email_claim_until,n.created_at),d.id
             limit %s
            """,
            (scan_until, list(SCOPED_NOTIFICATION_TYPES), source_admitted, PROTOCOL_NAME,
             after[0] if after else None, after[0] if after else None,
             after[1] if after else None, max(1, int(limit))),
        )
        return [dict(row) for row in await cur.fetchall()]


async def get_delivery(
    *, conn: Any, delivery_id: str, for_update: bool = False,
) -> dict[str, Any] | None:
    """Read canonical intent; callers reserve source locks before FOR UPDATE."""
    query = f"""
        select {_DELIVERY_COLUMNS}
          from app.notification_deliveries d
          join app.notifications n on n.id=d.notification_id
         where d.id=%s::uuid
    """
    if for_update:
        query += " for update of d"
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, (delivery_id,))
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _result(conn: Any, query: str, values: tuple[Any, ...]) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, values)
        row = await cur.fetchone()
    if row is None or not isinstance(row["result"], dict):
        raise RuntimeError("notification_email_writer_result_missing")
    return dict(row["result"])


async def adopt(*, conn: Any, delivery_id: str) -> dict[str, Any]:
    return await _result(conn, "select app.notification_email_adopt(%s::uuid) as result", (delivery_id,))


async def prepare_handoff(
    *, conn: Any, delivery_id: str, claim_token: str,
    envelope: Mapping[str, Any], render_revision: str,
) -> dict[str, Any]:
    return await _result(
        conn,
        "select app.notification_email_prepare_handoff(%s::uuid,%s::uuid,%s::jsonb,%s::text) as result",
        (delivery_id, claim_token, Jsonb(dict(envelope)), render_revision),
    )


async def record_outcome(
    *, conn: Any, delivery_id: str, claim_token: str, outcome: str,
    provider_message_id: str | None = None, http_status: int | None = None,
    provider_code: str | None = None, reason_code: str | None = None,
    retry_after_seconds: int | None = None,
) -> dict[str, Any]:
    return await _result(
        conn,
        "select app.notification_email_record_outcome("
        "%s::uuid,%s::uuid,%s::text,%s::text,%s::smallint,%s::text,%s::text,%s::integer) as result",
        (delivery_id, claim_token, outcome, provider_message_id, http_status,
         provider_code, reason_code, retry_after_seconds),
    )


async def expire_claim(*, conn: Any, delivery_id: str, claim_token: str) -> dict[str, Any]:
    return await _result(
        conn, "select app.notification_email_expire_claim(%s::uuid,%s::uuid) as result",
        (delivery_id, claim_token),
    )


async def suppress(*, conn: Any, delivery_id: str, reason_code: str) -> dict[str, Any]:
    return await _result(
        conn, "select app.notification_email_suppress(%s::uuid,%s::text) as result",
        (delivery_id, reason_code),
    )
