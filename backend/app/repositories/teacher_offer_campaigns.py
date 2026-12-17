
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Sequence

from psycopg.rows import dict_row


# Shared by both preview writers and freshness checks. Version 4 puts the
# current price and offer action immediately after the introduction.
# Version 5 also binds the v3 education/membership block to a current preview.
# Version 6 moves the two-sentence membership summary below the narrative.
# Version 7 also emphasizes included membership immediately before the CTA.
# Version 8 compares separate courses plus the included monthly memberships.
# Version 9 emphasizes price/saving, subordinates calculation and repeats CTA.
COMPOSITION_VERSION = 9


_CAMPAIGN_COLUMNS = """
    c.id::text as id,
    c.teacher_id::text as teacher_id,
    c.special_offer_id::text as special_offer_id,
    c.starts_at,
    c.ends_at,
    c.audience_kind,
    c.letter_subject,
    c.letter_title,
    c.letter_heading,
    c.letter_body,
    c.letter_paragraph_secondary,
    c.letter_cta_label,
    c.lifecycle_status,
    c.audience_total,
    c.audience_suppressed_ownership,
    c.audience_reachable,
    c.audience_resolved_at,
    c.dispatched_at,
    c.elapsed_at,
    c.cancelled_at,
    c.preview_sent_at,
    c.content_updated_at,
    c.preview_composition_version,
    c.content_source_kind,
    c.occurrence_schedule_revision,
    c.occurrence_schedule_hash,
    c.legacy_content_promoted_at,
    c.legacy_seed_occurrence_id::text as legacy_seed_occurrence_id,
    c.legacy_seed_content_hash,
    c.occurrence_content_freeze_hash,
    c.recurrence_completed_at,
    c.cancelled_by::text as cancelled_by,
    c.cancellation_reason,
    c.cancellation_source_status,
    c.created_at,
    c.updated_at
"""


# Project all audience types into the same user_id, email, suppressed and reason columns.
_AUDIENCE_ALL_ACTIVE_LEARNERS = """
    select a.user_id
      from app.auth_subjects as a
     where a.deletion_state::text = 'active'
       and a.role::text = 'learner'
"""

_AUDIENCE_ALL_MEMBERS = """
    select distinct a.user_id
      from app.memberships as m
      join app.auth_subjects as a
        on a.user_id = m.user_id
       and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
     where m.status::text = 'active'
       and (m.expires_at is null or m.expires_at > now())
"""

_AUDIENCE_OWN_LEARNERS = """
    select distinct a.user_id
      from app.course_enrollments as e
      join app.courses as c
        on c.id = e.course_id
      join app.auth_subjects as a
        on a.user_id = e.user_id
       and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
     where c.teacher_id = %(teacher_id)s::uuid
"""

AUDIENCE_KINDS: tuple[str, ...] = (
    "all_active_learners", "all_members", "own_learners",
)


def _audience_source(audience_kind: str) -> str:
    if audience_kind == "all_active_learners":
        return _AUDIENCE_ALL_ACTIVE_LEARNERS
    if audience_kind == "all_members":
        return _AUDIENCE_ALL_MEMBERS
    if audience_kind == "own_learners":
        return _AUDIENCE_OWN_LEARNERS
    raise ValueError(f"unsupported audience kind: {audience_kind}")


async def resolve_audience(
    conn: Any,
    *,
    audience_kind: str,
    teacher_id: str,
    special_offer_id: str,
) -> list[dict[str, Any]]:
    """Resolve each member's ownership exclusion in a single audience query."""
    query = f"""
        with audience as (
            {_audience_source(audience_kind)}
        )
        select audience.user_id::text as user_id,
               u.email as email,
               s.suppressed as suppressed,
               s.reason as suppression_reason
          from audience
          left join auth.users as u
            on u.id = audience.user_id
          cross join lateral app.teacher_offer_campaign_suppression(
              audience.user_id,
              %(special_offer_id)s::uuid
          ) as s
         order by audience.user_id
    """
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            query,
            {"teacher_id": teacher_id, "special_offer_id": special_offer_id},
        )
        return [dict(row) for row in await cur.fetchall()]


async def current_audience_contains(
    conn: Any,
    *,
    audience_kind: str,
    teacher_id: str,
    user_id: str,
) -> bool:
    """Recheck the chosen audience immediately before an email handoff."""
    query = f"""
        select exists (
            select 1 from ({_audience_source(audience_kind)}) as audience
             where audience.user_id = %(user_id)s::uuid
        )
    """
    async with conn.cursor() as cur:
        await cur.execute(query, {"teacher_id": teacher_id, "user_id": user_id})
        row = await cur.fetchone()
    return bool(row and row[0])


async def read_campaign_suppression(
    conn: Any,
    *,
    user_id: str,
    special_offer_id: str,
) -> tuple[bool, str]:
    """Apply the same rule to one recipient. Deny delivery if no result is available."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select s.suppressed, s.reason
              from app.teacher_offer_campaign_suppression(%s::uuid, %s::uuid) as s
            """,
            (user_id, special_offer_id),
        )
        row = await cur.fetchone()
    if row is None:
        return True, "undeterminable_no_row"
    return bool(row["suppressed"]), str(row["reason"] or "")


async def insert_campaign(
    conn: Any,
    *,
    teacher_id: str,
    special_offer_id: str,
    starts_at: datetime,
    ends_at: datetime,
    audience_kind: str,
    letter: Mapping[str, str] | None,
    content_source_kind: str = "legacy_campaign",
) -> dict[str, Any]:
    stored_letter = dict(letter or {})
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            insert into app.teacher_offer_campaigns (
                teacher_id,
                special_offer_id,
                starts_at,
                ends_at,
                audience_kind,
                content_source_kind,
                letter_subject,
                letter_title,
                letter_heading,
                letter_body,
                letter_paragraph_secondary,
                letter_cta_label
            )
            values (
                %(teacher_id)s::uuid,
                %(special_offer_id)s::uuid,
                %(starts_at)s,
                %(ends_at)s,
                %(audience_kind)s,
                %(content_source_kind)s,
                %(subject)s,
                %(title)s,
                %(heading)s,
                %(body)s,
                %(paragraph_secondary)s,
                %(cta_label)s
            )
            returning {_CAMPAIGN_COLUMNS.replace("c.", "")}
            """,
            {
                "teacher_id": teacher_id,
                "special_offer_id": special_offer_id,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "audience_kind": audience_kind,
                "content_source_kind": content_source_kind,
                "subject": stored_letter.get("subject"),
                "title": stored_letter.get("title"),
                "heading": stored_letter.get("heading"),
                "body": stored_letter.get("body"),
                "paragraph_secondary": stored_letter.get("paragraph_secondary"),
                "cta_label": stored_letter.get("cta_label"),
            },
        )
        row = await cur.fetchone()
    return dict(row) if row else {}


# Match the three live states in the unique index on active campaigns per offer.
LIVE_LIFECYCLE_STATUSES: tuple[str, ...] = ("draft", "sending", "sent")


async def find_live_campaign_for_offer(
    conn: Any,
    *,
    special_offer_id: str,
) -> dict[str, Any] | None:
    """Find the offer's live campaign, excluding expired and cancelled campaigns."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_CAMPAIGN_COLUMNS}
              from app.teacher_offer_campaigns as c
             where c.special_offer_id = %s::uuid
               and c.lifecycle_status = any(%s)
             limit 1
            """,
            (special_offer_id, list(LIVE_LIFECYCLE_STATUSES)),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def read_live_campaign_window(
    conn: Any,
    *,
    special_offer_id: str,
) -> dict[str, Any]:
    """Evaluate the campaign window against the database clock using the expiry query's predicate."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select min(c.ends_at) as campaign_ends_at,
                   coalesce(min(c.ends_at) <= clock_timestamp(), false)
                     as campaign_window_elapsed
              from app.teacher_offer_campaigns as c
             where c.special_offer_id = %s::uuid
               and c.lifecycle_status = any(%s)
            """,
            (str(special_offer_id), list(LIVE_LIFECYCLE_STATUSES)),
        )
        row = await cur.fetchone()
    return {
        "campaign_ends_at": row["campaign_ends_at"] if row else None,
        "campaign_window_elapsed": bool(row and row["campaign_window_elapsed"]),
    }


async def read_offer_letter_image_changed_at(
    conn: Any,
    *,
    special_offer_id: str,
) -> datetime | None:
    """Return the creation time of the active composite image used in the email."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select o.created_at
              from app.special_offer_composite_image_outputs as o
             where o.special_offer_id = %s::uuid
            """,
            (str(special_offer_id),),
        )
        row = await cur.fetchone()
    return row["created_at"] if row else None


async def read_offer_letter_image_times(
    conn: Any,
    *,
    special_offer_ids: Sequence[str],
) -> dict[str, datetime]:
    """Fetch the latest email image timestamps for several offers in one query."""
    normalized = sorted({str(item) for item in special_offer_ids if item})
    if not normalized:
        return {}
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select o.special_offer_id::text as special_offer_id,
                   o.created_at
              from app.special_offer_composite_image_outputs as o
             where o.special_offer_id = any(%s::uuid[])
            """,
            (normalized,),
        )
        rows = await cur.fetchall()
    return {str(row["special_offer_id"]): row["created_at"] for row in rows}


async def update_campaign_draft(
    conn: Any,
    *,
    campaign_id: str,
    starts_at: datetime,
    ends_at: datetime,
    audience_kind: str,
    letter: Mapping[str, str] | None,
) -> dict[str, Any] | None:
    """Replace a draft only while its state is still draft. Return None if the condition no longer holds."""
    stored_letter = dict(letter or {})
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            update app.teacher_offer_campaigns as c
               set starts_at = %(starts_at)s,
                   ends_at = %(ends_at)s,
                   audience_kind = %(audience_kind)s,
                   letter_subject = case when c.content_source_kind = 'legacy_campaign'
                       then %(subject)s else c.letter_subject end,
                   letter_title = case when c.content_source_kind = 'legacy_campaign'
                       then %(title)s else c.letter_title end,
                   letter_heading = case when c.content_source_kind = 'legacy_campaign'
                       then %(heading)s else c.letter_heading end,
                   letter_body = case when c.content_source_kind = 'legacy_campaign'
                       then %(body)s else c.letter_body end,
                   letter_paragraph_secondary = case
                       when c.content_source_kind = 'legacy_campaign'
                       then %(paragraph_secondary)s
                       else c.letter_paragraph_secondary end,
                   letter_cta_label = case when c.content_source_kind = 'legacy_campaign'
                       then %(cta_label)s else c.letter_cta_label end
             where c.id = %(campaign_id)s::uuid
               and c.lifecycle_status = 'draft'
            returning {_CAMPAIGN_COLUMNS}
            """,
            {
                "campaign_id": campaign_id,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "audience_kind": audience_kind,
                "subject": stored_letter.get("subject"),
                "title": stored_letter.get("title"),
                "heading": stored_letter.get("heading"),
                "body": stored_letter.get("body"),
                "paragraph_secondary": stored_letter.get("paragraph_secondary"),
                "cta_label": stored_letter.get("cta_label"),
            },
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_campaign(
    conn: Any,
    campaign_id: str,
    *,
    for_update: bool = False,
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_CAMPAIGN_COLUMNS}
              from app.teacher_offer_campaigns as c
             where c.id = %s::uuid
             {"for update" if for_update else ""}
            """,
            (campaign_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_campaigns_for_teacher(
    conn: Any,
    *,
    teacher_id: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_CAMPAIGN_COLUMNS}
              from app.teacher_offer_campaigns as c
             where c.teacher_id = %s::uuid
             order by c.created_at desc
             limit %s
            """,
            (teacher_id, max(1, int(limit))),
        )
        return [dict(row) for row in await cur.fetchall()]


async def replace_recipients(
    conn: Any,
    *,
    campaign_id: str,
    recipients: Sequence[Mapping[str, Any]],
) -> None:
    """Replace the complete audience of an unsent campaign, removing any members who are no longer eligible."""
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from app.teacher_offer_campaign_recipients "
            "where campaign_id = %s::uuid",
            (campaign_id,),
        )
        for recipient in recipients:
            await cur.execute(
                """
                insert into app.teacher_offer_campaign_recipients (
                    campaign_id,
                    user_id,
                    outcome,
                    outcome_reason
                )
                values (%s::uuid, %s::uuid, %s, %s)
                on conflict (campaign_id, user_id) do nothing
                """,
                (
                    campaign_id,
                    str(recipient["user_id"]),
                    str(recipient["outcome"]),
                    recipient.get("outcome_reason"),
                ),
            )


async def append_recipients(
    conn: Any,
    *,
    campaign_id: str,
    recipients: Sequence[Mapping[str, Any]],
) -> None:
    """Retain prior audience evidence while adding identities found at an occurrence."""
    async with conn.cursor() as cur:
        for recipient in recipients:
            await cur.execute(
                """
                insert into app.teacher_offer_campaign_recipients (
                    campaign_id, user_id, outcome, outcome_reason
                )
                select c.id, %s::uuid, %s, %s
                  from app.teacher_offer_campaigns c
                 where c.id = %s::uuid
                   and c.lifecycle_status = 'sending'
                   and c.content_source_kind = 'occurrence'
                on conflict (campaign_id, user_id) do nothing
                """,
                (
                    str(recipient["user_id"]),
                    str(recipient["outcome"]),
                    recipient.get("outcome_reason"),
                    campaign_id,
                ),
            )


async def update_audience_counts(
    conn: Any,
    *,
    campaign_id: str,
    audience_total: int,
    audience_suppressed_ownership: int,
    audience_reachable: int,
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaigns
               set audience_total = %s,
                   audience_suppressed_ownership = %s,
                   audience_reachable = %s,
                   audience_resolved_at = now()
             where id = %s::uuid
            """,
            (
                int(audience_total),
                int(audience_suppressed_ownership),
                int(audience_reachable),
                campaign_id,
            ),
        )


async def list_queued_recipients(
    conn: Any,
    *,
    campaign_id: str,
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select r.user_id::text as user_id
              from app.teacher_offer_campaign_recipients as r
             where r.campaign_id = %s::uuid
               and r.outcome = 'queued'
             order by r.user_id
            """,
            (campaign_id,),
        )
        return [dict(row) for row in await cur.fetchall()]


async def list_recipients_for_update(
    conn: Any,
    *,
    campaign_id: str,
) -> list[dict[str, Any]]:
    """Lock the complete frozen-audience ledger in canonical identity order."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select r.id::text as id,
                   r.user_id::text as user_id,
                   r.outcome,
                   r.outcome_reason,
                   r.outcome_at,
                   r.notification_id::text as notification_id
              from app.teacher_offer_campaign_recipients as r
             where r.campaign_id = %s::uuid
             order by r.id
             for update of r
            """,
            (campaign_id,),
        )
        return [dict(row) for row in await cur.fetchall()]


async def attach_notification(
    conn: Any,
    *,
    campaign_id: str,
    user_id: str,
    notification_id: str,
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_recipients
               set notification_id = %s::uuid,
                   outcome_at = now()
             where campaign_id = %s::uuid
               and user_id = %s::uuid
               and outcome = 'queued'
            """,
            (notification_id, campaign_id, user_id),
        )


async def mark_recipient_outcome(
    conn: Any,
    *,
    campaign_id: str,
    user_id: str,
    outcome: str,
    outcome_reason: str | None,
) -> None:
    """Clear notification_id when reassessing eligibility at send time."""
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_recipients
               set outcome = %s,
                   outcome_reason = %s,
                   outcome_at = now(),
                   notification_id = case when %s = 'queued'
                                          then notification_id
                                          else null end
             where campaign_id = %s::uuid
               and user_id = %s::uuid
            """,
            (outcome, outcome_reason, outcome, campaign_id, user_id),
        )


async def set_lifecycle_status(
    conn: Any,
    *,
    campaign_id: str,
    next_status: str,
    expected_current: Sequence[str],
    stamp_column: str | None = None,
) -> bool:
    """Move a campaign from an expected state and record the time in an allowed timestamp column."""
    allowed_stamps = {"dispatched_at", "elapsed_at", "cancelled_at"}
    if stamp_column is not None and stamp_column not in allowed_stamps:
        raise ValueError(f"unsupported stamp column: {stamp_column}")
    stamp_sql = f", {stamp_column} = now()" if stamp_column else ""
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update app.teacher_offer_campaigns
               set lifecycle_status = %s{stamp_sql}
             where id = %s::uuid
               and lifecycle_status = any(%s)
            """,
            (next_status, campaign_id, list(expected_current)),
        )
        return int(cur.rowcount or 0) > 0


async def read_member_delivery_guard(
    conn: Any,
    *,
    campaign_id: str,
) -> dict[str, bool]:
    """Read the member-delivery boundary used by draft discard.

    `app.notification_deliveries` owns delivery truth. The recipient ledger's
    `notification_id` is the canonical path to that truth. An attached
    notification without a delivery row is impossible in the current dispatch
    transaction, so it is reported separately and callers must fail closed.
    """
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select exists (
                     select 1
                       from app.teacher_offer_campaign_recipients as r
                       join app.notification_deliveries as d
                         on d.notification_id = r.notification_id
                      where r.campaign_id = %(campaign_id)s::uuid
                   ) as has_member_delivery,
                   exists (
                     select 1
                       from app.teacher_offer_campaign_recipients as r
                      where r.campaign_id = %(campaign_id)s::uuid
                        and r.notification_id is not null
                        and not exists (
                          select 1
                            from app.notification_deliveries as d
                           where d.notification_id = r.notification_id
                        )
                   ) as has_inconsistent_attachment
            """,
            {"campaign_id": campaign_id},
        )
        row = await cur.fetchone()
    if row is None:
        return {
            "has_member_delivery": False,
            "has_inconsistent_attachment": True,
        }
    return {
        "has_member_delivery": bool(row["has_member_delivery"]),
        "has_inconsistent_attachment": bool(row["has_inconsistent_attachment"]),
    }


async def discard_draft(
    conn: Any,
    *,
    campaign_id: str,
    teacher_id: str,
    reason: str,
) -> dict[str, Any] | None:
    """Conditionally retain and cancel exactly one teacher-owned draft."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            update app.teacher_offer_campaigns as c
               set lifecycle_status = 'cancelled',
                   cancelled_at = clock_timestamp(),
                   cancelled_by = %(teacher_id)s::uuid,
                   cancellation_reason = %(reason)s,
                   cancellation_source_status = 'draft'
             where c.id = %(campaign_id)s::uuid
               and c.teacher_id = %(teacher_id)s::uuid
               and c.lifecycle_status = 'draft'
            returning {_CAMPAIGN_COLUMNS}
            """,
            {
                "campaign_id": campaign_id,
                "teacher_id": teacher_id,
                "reason": reason,
            },
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def record_preview_sent(
    conn: Any,
    *,
    campaign_id: str,
) -> dict[str, Any] | None:
    """Record preview proof after email success, while the draft is locked."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            update app.teacher_offer_campaigns as c
               set preview_sent_at = clock_timestamp(),
                   preview_composition_version = %(composition_version)s
             where c.id = %(campaign_id)s::uuid
               and c.lifecycle_status = 'draft'
            returning {_CAMPAIGN_COLUMNS}
            """,
            {"campaign_id": campaign_id, "composition_version": COMPOSITION_VERSION},
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_elapsed_campaigns(
    conn: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    """List overdue campaigns that have yet to close."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select {_CAMPAIGN_COLUMNS}
              from app.teacher_offer_campaigns as c
             where c.lifecycle_status in ('draft', 'sending', 'sent')
               and c.ends_at <= %(now)s::timestamptz
             order by c.ends_at asc, c.id asc
             limit %(limit)s
            """,
            {"now": now, "limit": max(1, int(limit))},
        )
        return [dict(row) for row in await cur.fetchall()]


async def member_campaign_reach(
    conn: Any,
    *,
    user_id: str,
    since: datetime | None = None,
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select campaign_id::text as campaign_id,
                   teacher_id::text as teacher_id,
                   special_offer_id::text as special_offer_id,
                   reached_at
              from app.member_campaign_reach(%s::uuid, %s)
            """,
            (user_id, since),
        )
        return [dict(row) for row in await cur.fetchall()]


__all__ = [
    "AUDIENCE_KINDS",
    "LIVE_LIFECYCLE_STATUSES",
    "append_recipients",
    "attach_notification",
    "current_audience_contains",
    "discard_draft",
    "find_live_campaign_for_offer",
    "get_campaign",
    "insert_campaign",
    "list_campaigns_for_teacher",
    "list_recipients_for_update",
    "list_elapsed_campaigns",
    "list_queued_recipients",
    "mark_recipient_outcome",
    "member_campaign_reach",
    "read_campaign_suppression",
    "read_live_campaign_window",
    "read_member_delivery_guard",
    "read_offer_letter_image_changed_at",
    "read_offer_letter_image_times",
    "record_preview_sent",
    "replace_recipients",
    "resolve_audience",
    "set_lifecycle_status",
    "update_audience_counts",
    "update_campaign_draft",
]
