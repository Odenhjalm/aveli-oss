"""Schedule one additive supplement; never replay or edit the original start."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..repositories import teacher_offer_campaigns as campaigns
from ..repositories import teacher_offer_campaign_supplements as repo
from .teacher_offer_campaign_content_service import (
    normalize_letter,
    canonical_content_hash,
)


def normalize_plan(plan: dict) -> dict:
    due = datetime.fromisoformat(plan["intro_due_at"])
    if due.tzinfo is None or due.utcoffset() is None:
        raise ValueError("introduction needs timezone")
    ids = [str(UUID(v)) for v in plan["followup_occurrence_ids"]]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("select distinct future occurrences")
    return dict(
        campaign_id=str(UUID(plan["campaign_id"])),
        teacher_id=str(UUID(plan["teacher_id"])),
        intro_due_at=due.astimezone(timezone.utc).isoformat(),
        followup_occurrence_ids=sorted(ids),
        letter=normalize_letter(plan["letter"]),
        minimum_gap_hours=24,
    )


def plan_hash(plan: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            normalize_plan(plan),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


async def preview(conn: Any, *, plan: dict, now: datetime | None = None) -> dict:
    plan = normalize_plan(plan)
    moment = now or datetime.now(timezone.utc)
    campaign = await campaigns.get_campaign(conn, plan["campaign_id"])
    if not campaign or str(campaign["teacher_id"]) != plan["teacher_id"]:
        raise ValueError("campaign owner mismatch")
    if (
        campaign["lifecycle_status"] != "sending"
        or campaign["content_source_kind"] != "occurrence"
    ):
        raise ValueError("an active explicit campaign is required")
    due = datetime.fromisoformat(plan["intro_due_at"])
    if not moment < due or not campaign["starts_at"] <= due < campaign["ends_at"]:
        raise ValueError("introduction must be future and inside campaign window")
    until = min(due + timedelta(hours=2), campaign["ends_at"])
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select id::text, due_at, send_until_at, lifecycle_status, draft_removed_at, supplement_id "
            "from app.teacher_offer_campaign_occurrences "
            "where campaign_id=%s and id=any(%s::uuid[]) order by due_at",
            (plan["campaign_id"], plan["followup_occurrence_ids"]),
        )
        rows = [dict(r) for r in await cur.fetchall()]
    if len(rows) != len(plan["followup_occurrence_ids"]) or any(
        r["lifecycle_status"] != "planned"
        or r["draft_removed_at"]
        or r["supplement_id"]
        or r["due_at"] < until + timedelta(hours=24)
        or r["due_at"] >= campaign["ends_at"]
        for r in rows
    ):
        raise ValueError(
            "followups must remain planned and leave 24h after the intro window; "
            "on a late start omit close/elapsed followups"
        )
    audience = await repo.candidate_rows(conn, campaign_id=plan["campaign_id"])
    new = [r for r in audience if not r["contact_reserved"]]
    return dict(
        plan_hash=plan_hash(plan),
        new_recipients=len(new),
        original_but_never_contacted=sum(r["in_original"] for r in new),
        previously_sent_eligible=sum(r["previously_sent"] for r in audience),
        pending_or_reserved=sum(
            r["contact_reserved"] and not r["previously_sent"] for r in audience
        ),
        intro_due_at=due.isoformat(),
        intro_send_until_at=until.isoformat(),
        followups=[dict(id=r["id"], due_at=r["due_at"].isoformat()) for r in rows],
        campaign=campaign,
    )


async def schedule(
    conn: Any, *, plan: dict, expected_plan_hash: str, now: datetime | None = None
) -> dict:
    """Caller owns session serialization; transactionally add journal + intro only."""
    plan = normalize_plan(plan)
    digest = plan_hash(plan)
    if digest != expected_plan_hash:
        raise ValueError("reviewed plan changed")
    async with conn.transaction():
        campaign = await campaigns.get_campaign(
            conn, plan["campaign_id"], for_update=True
        )
        if not campaign or str(campaign["teacher_id"]) != plan["teacher_id"]:
            raise ValueError("campaign owner mismatch")
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "select id::text, plan_hash from app.teacher_offer_campaign_supplements "
                "where campaign_id=%s",
                (plan["campaign_id"],),
            )
            existing = await cur.fetchone()
            if existing:
                if existing["plan_hash"] != digest:
                    raise ValueError("this campaign already has a different supplement")
                return dict(id=existing["id"], already_scheduled=True, plan_hash=digest)
        checked = await preview(conn, plan=plan, now=now)
        supplement_id, intro_id = str(uuid4()), str(uuid4())
        due = datetime.fromisoformat(checked["intro_due_at"])
        until = datetime.fromisoformat(checked["intro_send_until_at"])
        local = due.astimezone(ZoneInfo("Europe/Stockholm"))
        letter = plan["letter"]
        content_hash = canonical_content_hash(letter)
        async with conn.cursor() as cur:
            await cur.execute(
                "insert into app.teacher_offer_campaign_supplements "
                "(id,campaign_id,teacher_id,intro_occurrence_id,plan_hash,intro_letter,intro_content_hash,"
                "original_schedule_hash,original_content_hash) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    supplement_id,
                    plan["campaign_id"],
                    plan["teacher_id"],
                    intro_id,
                    digest,
                    Jsonb(letter),
                    content_hash,
                    campaign["occurrence_schedule_hash"],
                    campaign["occurrence_content_freeze_hash"],
                ),
            )
            await cur.execute(
                "insert into app.teacher_offer_campaign_occurrences "
                "(id,campaign_id,ordinal,stockholm_local_date,stockholm_local_time,due_at,send_until_at,supplement_id) "
                "select %s,%s,coalesce(max(ordinal),0)+1,%s,%s,%s,%s,%s "
                "from app.teacher_offer_campaign_occurrences where campaign_id=%s",
                (
                    intro_id,
                    plan["campaign_id"],
                    local.date(),
                    local.time().replace(tzinfo=None),
                    due,
                    until,
                    supplement_id,
                    plan["campaign_id"],
                ),
            )
            await cur.execute(
                "insert into app.teacher_offer_campaign_occurrence_contents "
                "(occurrence_id,campaign_id,letter_subject,letter_heading,letter_body,"
                "letter_paragraph_secondary,letter_cta_label,content_revision,content_hash,"
                "content_updated_at,provenance) values (%s,%s,%s,%s,%s,%s,%s,1,%s,now(),'manual')",
                (
                    intro_id,
                    plan["campaign_id"],
                    letter["subject"],
                    letter["heading"],
                    letter["body"],
                    letter["paragraph_secondary"],
                    letter["cta_label"],
                    content_hash,
                ),
            )
            for occurrence_id in plan["followup_occurrence_ids"]:
                await cur.execute(
                    "insert into app.teacher_offer_campaign_supplement_followups "
                    "(campaign_id,supplement_id,occurrence_id) values (%s,%s,%s)",
                    (plan["campaign_id"], supplement_id, occurrence_id),
                )
        return dict(
            id=supplement_id,
            intro_occurrence_id=intro_id,
            plan_hash=digest,
            already_scheduled=False,
            **{k: v for k, v in checked.items() if k not in ("campaign", "plan_hash")},
        )
