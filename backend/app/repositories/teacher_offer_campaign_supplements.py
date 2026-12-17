"""Additive audience journal. All mutations share the campaign serialization lock."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from psycopg.rows import dict_row


async def candidate_rows(conn: Any, *, campaign_id: str) -> list[dict[str, Any]]:
    """Current eligibility, including frozen recipients who never received mail."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select a.user_id::text as user_id,
                   exists(select 1 from app.teacher_offer_campaign_recipients r
                          where r.campaign_id=c.id and r.user_id=a.user_id) as in_original,
                   exists(select 1 from app.notifications n
                          join app.notification_deliveries d on d.notification_id=n.id
                          where n.user_id=a.user_id and n.type='teacher_offer_campaign'
                            and n.payload_json->>'campaign_id'=c.id::text
                            and d.channel='email' and d.status='sent') as previously_sent,
                   exists(select 1 from app.notifications n
                          join app.notification_deliveries d on d.notification_id=n.id
                          where n.user_id=a.user_id and n.type='teacher_offer_campaign'
                            and n.payload_json->>'campaign_id'=c.id::text
                            and d.channel='email' and
                            (d.status not in ('failed','suppressed') or exists (
                              select 1 from app.teacher_offer_campaign_delivery_attempts t
                              where t.notification_delivery_id=d.id and t.attempt_status in
                              ('claimed','provider_handoff','indeterminate','provider_accepted')
                            ))) as contact_reserved
              from app.teacher_offer_campaigns c
              join app.auth_subjects a on a.role::text='learner' and a.deletion_state::text='active'
              join auth.users u on u.id=a.user_id and nullif(btrim(u.email),'') is not null
              left join app.notification_preferences p
                on p.user_id=a.user_id and p.type='teacher_offer_campaign'
             where c.id=%s::uuid and coalesce(p.email_enabled,true)
               and not (select s.suppressed from app.teacher_offer_campaign_suppression(
                 a.user_id,c.special_offer_id) s)
             order by a.user_id
            """,
            (campaign_id,),
        )
        return [dict(row) for row in await cur.fetchall()]


async def selected_recipient_ids(conn: Any, *, campaign_id: str) -> set[str]:
    """Keep recipients who received a supplement intro on its sequence path."""
    async with conn.cursor() as cur:
        await cur.execute(
            "select user_id::text from app.teacher_offer_campaign_supplement_recipients "
            "where campaign_id=%s::uuid",
            (campaign_id,),
        )
        return {str(row[0]) for row in await cur.fetchall()}


async def select_intro_cohort(
    conn: Any, *, campaign_id: str, supplement_id: str, now: datetime
) -> None:
    """Freeze only once, at introduction materialization, never during preview."""
    async with conn.cursor() as cur:
        await cur.execute(
            "select cohort_materialized_at from app.teacher_offer_campaign_supplements "
            "where id=%s and campaign_id=%s for update",
            (supplement_id, campaign_id),
        )
        row = await cur.fetchone()
        if row is None or row[0] is not None:
            return
        candidates = await candidate_rows(conn, campaign_id=campaign_id)
        for candidate in candidates:
            if candidate["contact_reserved"]:
                continue
            await cur.execute(
                "insert into app.teacher_offer_campaign_supplement_recipients "
                "(campaign_id,supplement_id,user_id,selected_at) values (%s,%s,%s,%s) "
                "on conflict (campaign_id,user_id) do nothing",
                (campaign_id, supplement_id, candidate["user_id"], now),
            )
        await cur.execute(
            "update app.teacher_offer_campaign_supplements set cohort_materialized_at=%s "
            "where id=%s",
            (now, supplement_id),
        )


async def sequence_blocker(
    cur: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    user_id: str,
    now: datetime,
    notification_id: str | None = None,
) -> str | None:
    """Recheck accepted intro, recent delivery and ambiguous/in-flight handoff."""
    await cur.execute(
        """
        select s.intro_occurrence_id::text as intro_id, s.minimum_gap_hours,
               exists(select 1 from app.auth_subjects a where a.user_id=r.user_id
                      and a.deletion_state::text='active' and a.role::text='learner') as active_learner,
               exists(select 1 from app.teacher_offer_campaign_supplement_followups f
                      where f.supplement_id=s.id and f.occurrence_id=%s::uuid) as followup
          from app.teacher_offer_campaign_supplement_recipients r
          join app.teacher_offer_campaign_supplements s on s.id=r.supplement_id
         where r.campaign_id=%s::uuid and r.user_id=%s::uuid
        """,
        (occurrence_id, campaign_id, user_id),
    )
    row = await cur.fetchone()
    if row is None:
        return None  # original audience, unchanged
    data = dict(row)
    if not data["active_learner"]:
        return "supplement_recipient_no_longer_active_learner"
    is_intro = data["intro_id"] == occurrence_id
    if not is_intro and not data["followup"]:
        return "supplement_occurrence_not_authorized"
    await cur.execute(
        """
        select n.payload_json->>'occurrence_id' as occurrence_id, d.status,
               d.last_attempt_at as sent_at,
               exists(select 1 from app.teacher_offer_campaign_delivery_attempts t
                      where t.notification_delivery_id=d.id and t.attempt_status='provider_accepted'
                        and t.provider_message_id is not null) as accepted,
               exists(select 1 from app.teacher_offer_campaign_delivery_attempts t
                      where t.notification_delivery_id=d.id and t.attempt_status in
                        ('claimed','provider_handoff','indeterminate')) as unresolved
          from app.notifications n join app.notification_deliveries d on d.notification_id=n.id
         where n.user_id=%s::uuid and n.type='teacher_offer_campaign'
           and n.payload_json->>'campaign_id'=%s and d.channel='email'
           and (%s::uuid is null or n.id<>%s::uuid)
        """,
        (user_id, campaign_id, notification_id, notification_id),
    )
    contacts = [dict(r) for r in await cur.fetchall()]
    if any(
        r["unresolved"] or r["status"] not in ("sent", "failed", "suppressed")
        for r in contacts
    ):
        return "supplement_prior_delivery_pending_or_indeterminate"
    sent = [r for r in contacts if r["status"] == "sent" or r["accepted"]]
    if is_intro:
        return "supplement_already_contacted" if sent else None
    if not any(r["occurrence_id"] == data["intro_id"] and r["accepted"] for r in sent):
        return "supplement_intro_receipt_missing"
    if any(
        r["sent_at"] is None
        or now - r["sent_at"] < timedelta(hours=data["minimum_gap_hours"])
        for r in sent
    ):
        return "supplement_minimum_gap_not_met"
    return None


async def occurrence_audience(
    conn: Any,
    *,
    campaign_id: str,
    occurrence: dict,
    now: datetime,
    original: list[dict],
) -> list[dict]:
    intro_batch = occurrence.get("supplement_id")
    if intro_batch:
        await select_intro_cohort(
            conn, campaign_id=campaign_id, supplement_id=str(intro_batch), now=now
        )
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select r.id::text as supplement_recipient_id, r.user_id::text as user_id,
                   null::text as base_recipient_id, 'queued' as outcome, null::text as outcome_reason,
                   exists(select 1 from app.auth_subjects a join auth.users u on u.id=a.user_id
                          where a.user_id=r.user_id and a.deletion_state::text='active'
                            and a.role::text='learner' and nullif(btrim(u.email),'') is not null) as has_usable_email
              from app.teacher_offer_campaign_supplement_recipients r
              join app.teacher_offer_campaign_supplements s on s.id=r.supplement_id
             where r.campaign_id=%s::uuid and
               (s.intro_occurrence_id=%s::uuid or exists (
                 select 1 from app.teacher_offer_campaign_supplement_followups f
                 where f.supplement_id=s.id and f.occurrence_id=%s::uuid))
             order by r.id
            """,
            (campaign_id, occurrence["id"], occurrence["id"]),
        )
        members = [dict(r) for r in await cur.fetchall()]
        for member in members:
            blocker = await sequence_blocker(
                cur,
                campaign_id=campaign_id,
                occurrence_id=occurrence["id"],
                user_id=member["user_id"],
                now=now,
            )
            if blocker:
                member.update(outcome="suppressed_sequence", outcome_reason=blocker)
    # The single already-frozen but unmailed person gets one supplement origin.
    ids = {r["user_id"] for r in members}
    return (
        [] if intro_batch else [r for r in original if r["user_id"] not in ids]
    ) + members
