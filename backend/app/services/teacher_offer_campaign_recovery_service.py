"""Operator recovery of proven pre-provider failures through canonical delivery.

No public route. Call start_recovery with a freshly previewed replacement draft;
the old campaign must first be cancelled through its normal cancellation service.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from ..repositories import teacher_offer_campaigns as campaigns
from . import teacher_offer_campaign_start_service as starts


def deadline_subject(*, due_at: datetime, ends_at: datetime) -> str:
    zone = ZoneInfo("Europe/Stockholm")
    days = (ends_at.astimezone(zone).date() - due_at.astimezone(zone).date()).days
    if days < 0:
        raise ValueError("campaign_already_ended")
    prefix = "Sista dagen" if days == 0 else f"{days} dag{'ar' if days != 1 else ''} kvar"
    return f"{prefix} – Utbilda dig till healingterapeut"


async def verified_failed_users(conn: Any, *, source_occurrence_id: str,
                                replacement: dict[str, Any]) -> frozenset[str]:
    source_id = str(UUID(source_occurrence_id))
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""
            select c.id::text, c.teacher_id::text, c.special_offer_id::text,
                   c.lifecycle_status, o.lifecycle_status as occurrence_status
              from app.teacher_offer_campaign_occurrences o
              join app.teacher_offer_campaigns c on c.id=o.campaign_id
             where o.id=%s::uuid for update of c, o
        """, (source_id,))
        source = await cur.fetchone()
        if (not source or source['lifecycle_status'] != 'cancelled'
                or source['id'] == replacement['id']
                or source['teacher_id'] != str(replacement['teacher_id'])
                or source['special_offer_id'] != str(replacement['special_offer_id'])):
            raise ValueError('campaign_recovery_source_invalid')
        await cur.execute("""select count(*) as n
            from app.teacher_offer_campaign_delivery_attempts where occurrence_id=%s::uuid""", (source_id,))
        if (await cur.fetchone())['n']:
            raise ValueError('campaign_recovery_provider_history_present')
        await cur.execute("""select count(*) as n
            from app.teacher_offer_campaign_occurrence_recipients r
            join app.notification_deliveries d on d.notification_id=r.notification_id
            where r.occurrence_id=%s::uuid and d.channel='email'
              and (d.status not in ('failed','suppressed') or d.email_provider_message_id is not null)""", (source_id,))
        if (await cur.fetchone())['n']:
            raise ValueError('campaign_recovery_source_delivery_reserved')
        prefix = f'teacher_offer_campaign:recovery:{source_id}:'
        await cur.execute("""select count(*) as n from app.notifications
            where type='teacher_offer_campaign'
              and left(dedup_key,length(%s))=%s""", (prefix, prefix))
        if (await cur.fetchone())['n']:
            raise ValueError('campaign_recovery_already_reserved')
        await cur.execute("""
            select r.user_id::text, lower(btrim(u.email)) as address
              from app.teacher_offer_campaign_occurrence_recipients r
              join app.notification_deliveries d on d.notification_id=r.notification_id
              left join auth.users u on u.id=r.user_id
             where r.occurrence_id=%s::uuid and r.eligibility_outcome='eligible'
               and d.channel='email' and d.status='failed'
               and d.error_text='education_campaign_preview_stale'
               and d.email_provider_message_id is null
             order by r.user_id for update of r, d
        """, (source_id,))
        rows = await cur.fetchall()
    users = frozenset(r['user_id'] for r in rows)
    addresses = [r['address'] for r in rows if r['address']]
    if not users or len(users) != len(rows) or len(set(addresses)) != len(addresses):
        raise ValueError('campaign_recovery_cohort_not_unique')
    return users


async def verified_cancelled_users(conn: Any, *, source_occurrence_id: str,
                                   replacement: dict[str, Any]) -> frozenset[str]:
    """Resume only definitively unsent recipients after an authorized copy stop.

    Accepted or ambiguous provider handoffs are never eligible. This is separate
    from the original all-failed recovery proof, which remains stricter.
    """
    source_id = str(UUID(source_occurrence_id))
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""select c.id::text,c.teacher_id::text,c.special_offer_id::text,
            c.lifecycle_status,c.cancellation_reason,o.lifecycle_status as occurrence_status
            from app.teacher_offer_campaign_occurrences o
            join app.teacher_offer_campaigns c on c.id=o.campaign_id
            where o.id=%s::uuid for update of c,o""", (source_id,))
        source = await cur.fetchone()
        if (not source or source['lifecycle_status'] != 'cancelled'
                or source['occurrence_status'] != 'cancelled'
                or source['cancellation_reason'] != 'teacher_cancelled_campaign'
                or source['id'] == str(replacement['id'])
                or source['teacher_id'] != str(replacement['teacher_id'])
                or source['special_offer_id'] != str(replacement['special_offer_id'])):
            raise ValueError('campaign_recovery_source_invalid')
        await cur.execute("""select count(*) as n from app.teacher_offer_campaign_delivery_attempts
            where campaign_id=%s::uuid and attempt_status in ('claimed','provider_handoff','indeterminate')""", (source['id'],))
        if (await cur.fetchone())['n']:
            raise ValueError('campaign_recovery_provider_history_unresolved')
        prefix = f'teacher_offer_campaign:recovery:{source_id}:'
        await cur.execute("""select count(*) as n from app.notifications
            where type='teacher_offer_campaign' and left(dedup_key,length(%s))=%s""", (prefix,prefix))
        if (await cur.fetchone())['n']:
            raise ValueError('campaign_recovery_already_reserved')
        await cur.execute("""select r.user_id::text,lower(btrim(u.email)) as address
            from app.teacher_offer_campaign_occurrence_recipients r
            join app.notification_deliveries d on d.notification_id=r.notification_id
            left join auth.users u on u.id=r.user_id
            where r.occurrence_id=%s::uuid and r.eligibility_outcome='eligible'
              and r.cancellation_reason='teacher_cancelled_campaign'
              and d.channel='email' and d.status='suppressed'
              and d.error_text='teacher_cancelled_campaign' and d.email_provider_message_id is null
              and not exists(select 1 from app.teacher_offer_campaign_delivery_attempts a
                             where a.notification_delivery_id=d.id)
            order by r.user_id for update of r,d""", (source_id,))
        rows = await cur.fetchall()
    users = frozenset(r['user_id'] for r in rows)
    addresses = [r['address'] for r in rows if r['address']]
    if not users or len(users) != len(rows) or len(set(addresses)) != len(addresses):
        raise ValueError('campaign_recovery_cohort_not_unique')
    return users


async def start_recovery(conn: Any, *, campaign_id: str, teacher_id: str,
                         occurrence_id: str, source_occurrence_id: str,
                         expected_failed_count: int, expected_schedule_revision: int,
                         expected_schedule_hash: str, expected_contents: list[dict],
                         include_current_audience: bool = False,
                         source_kind: str = 'pre_provider_failure') -> dict:
    """Caller commits once, after start + bounded materialization have succeeded.

The target is still draft when its row lock is taken. The ordinary worker cannot
observe an accepted but unfiltered occurrence. Source row lock prevents concurrent
replacement campaigns from reserving the same failed cohort.
"""
    from . import teacher_offer_campaign_recurrence_worker as worker
    campaign = await campaigns.get_campaign(conn, campaign_id, for_update=True)
    if not campaign or campaign['lifecycle_status'] != 'draft':
        raise ValueError('campaign_recovery_requires_draft')
    if str(campaign['teacher_id']) != str(UUID(teacher_id)):
        raise ValueError('campaign_recovery_owner_mismatch')
    async with conn.cursor() as cur:
        await cur.execute("""select id::text from app.teacher_offer_campaign_occurrences
            where campaign_id=%s::uuid and draft_removed_at is null
            order by ordinal limit 1""", (campaign_id,))
        first = await cur.fetchone()
    if not first or first[0] != str(UUID(occurrence_id)):
        raise ValueError('campaign_recovery_first_occurrence_required')
    if source_kind == 'cancelled_remainder':
        if include_current_audience:
            raise ValueError('campaign_recovery_remainder_must_be_bounded')
        verifier = verified_cancelled_users
    elif source_kind == 'pre_provider_failure':
        verifier = verified_failed_users
    else:
        raise ValueError('campaign_recovery_source_kind_invalid')
    users = await verifier(conn, source_occurrence_id=source_occurrence_id,
                           replacement=campaign)
    if len(users) != expected_failed_count:
        raise ValueError('campaign_recovery_cohort_changed')
    started = await starts.start_occurrence_campaign(
        campaign_id=campaign_id, teacher_id=teacher_id,
        expected_schedule_revision=expected_schedule_revision,
        expected_schedule_hash=expected_schedule_hash, expected_contents=expected_contents,
        conn=conn)
    moved = await worker._materialize_occurrence(
        conn, occurrence_id=occurrence_id, now=datetime.now(timezone.utc),
        recovery_user_ids=users, recovery_source_occurrence_id=source_occurrence_id,
        recovery_include_current_audience=include_current_audience)
    if not moved:
        raise ValueError('campaign_recovery_not_materialized')
    return {'campaign_id': started['campaign_id'], 'source_failed_count': len(users),
            'occurrence_id': occurrence_id, 'source_occurrence_id': source_occurrence_id}
