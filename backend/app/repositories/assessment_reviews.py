from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, Sequence
from uuid import uuid4

from psycopg.rows import dict_row


async def snapshot(*, version_id: str, conn: Any) -> tuple[dict, str]:
    async with conn.cursor() as cur:
        await cur.execute(
            "select s,app.assessment_jsonb_sha256(s) from (select app.assessment_review_snapshot_v1(%s::uuid) s) x",
            (version_id,),
        )
        row = await cur.fetchone()
    return row[0], row[1]


async def reserve_source_change(*, family_ids: Sequence[str], conn: Any,
                                subject_ids: Sequence[str] = ()) -> None:
    from ..services import assessment_review_notification_service as notices
    await conn.execute("select app.assessment_lock_protocol()")
    await conn.execute("select set_config('app.assessment_protocol','1',true)")
    recipients = await notices.review_recipient_subject_ids(family_ids=list(family_ids), conn=conn)
    subjects = sorted(set(map(str, subject_ids)) | set(map(str, recipients)))
    if subjects:
        active = (
            await (
                await conn.execute(
                    "select enforced_at is not null from app.course_achievement_protocol_control where id=1"
                )
            ).fetchone()
        )[0]
        await (
            await conn.execute(
                "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) order by user_id "
                + ("for update" if active else "for share"),
                (subjects,),
            )
        ).fetchall()


async def head(*, version_id: str, conn: Any) -> dict | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select h.*,s.revision_hash,s.original_assessment_id,s.original_version_id,s.snapshot,
            e.reason from app.assessment_review_heads h join app.assessment_review_submissions s on s.id=h.submission_id
            join app.assessment_review_events e on e.id=h.last_event_id where h.assessment_version_id=%s::uuid""",
            (version_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def submission(*, submission_id: str, conn: Any) -> dict | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select * from app.assessment_review_submissions where id=%s::uuid", (submission_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def command(*, actor_user_id: str, command_id: str, conn: Any) -> dict | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select * from app.assessment_review_events where actor_user_id=%s::uuid and command_id=%s::uuid",
            (actor_user_id, command_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


def binding_reference(binding: Any) -> str:
    return json.dumps(asdict(binding), sort_keys=True, separators=(",", ":"), default=str)


async def append_event(*, submission: dict, event_type: str, conn: Any,
                       previous_event_id: str | None = None, actor_user_id: str | None = None,
                       command_id: str | None = None, request_hash: str | None = None,
                       reason: str | None = None, source_ref: str | None = None,
                       reviewed_question_ids: Sequence[str] | None = None) -> dict:
    from ..services import assessment_review_notification_service as notices
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """insert into app.assessment_review_events
            (submission_id,previous_event_id,event_type,actor_user_id,command_id,request_hash,reason,source_ref,reviewed_question_ids)
            values (%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,%s,%s,%s,%s::uuid[]) returning *""",
            (
                str(submission["id"]),
                previous_event_id,
                event_type,
                actor_user_id,
                command_id,
                request_hash,
                reason,
                source_ref,
                list(reviewed_question_ids) if reviewed_question_ids is not None else None,
            ),
        )
        event = dict(await cur.fetchone())
        await cur.execute(
            (
                'insert into app.assessment_review_heads(assessment_version_id,submission_id,last_event_id,state)\n'
                '            values(%s::uuid,%s::uuid,%s::uuid,%s) on conflict(assessment_version_id) do update\n'
                '            set submission_id=excluded.submission_id,last_event_id=excluded.last_event_id,state=exclud'
                'ed.state,updated_at=clock_timestamp()'
            ),
            (str(submission["original_version_id"]), str(submission["id"]), str(event["id"]), event_type),
        )
    if event_type != "published":
        await notices.create_review_event_intents(event=event, submission=submission, conn=conn)
    return event


async def insert_submission(*, assessment_id: str, version_id: str, submitted_by: str, conn: Any) -> dict:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """insert into app.assessment_review_submissions
            (id,original_assessment_id,original_version_id,submitted_by,revision_format,revision_hash,snapshot)
            select %s::uuid,%s::uuid,%s::uuid,%s::uuid,'diploma-review-jsonb-v1',app.assessment_jsonb_sha256(s),s
            from(select app.assessment_review_snapshot_v1(%s::uuid) s) x returning *""",
            (str(uuid4()), assessment_id, version_id, submitted_by, version_id),
        )
        return dict(await cur.fetchone())


async def invalidate_changed(*, family_ids: Sequence[str], conn: Any,
                             source_ref: str = "source_changed") -> list[dict]:
    """Caller reserved recipients before source/core locks; never acquire them late."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""select s.*,h.last_event_id,
            app.assessment_review_snapshot_v1(h.assessment_version_id) as current_snapshot
            from app.assessment_review_heads h
            join app.assessment_review_submissions s on s.id=h.submission_id
            where h.state in ('requested','approved') and s.snapshot #>> '{assessment,course_family_id}'=any(%s::text[])
            and s.snapshot is distinct from app.assessment_review_snapshot_v1(h.assessment_version_id)
            order by s.original_assessment_id,h.assessment_version_id""", (list(map(str, family_ids)),))
        changed = [dict(row) for row in await cur.fetchall()]
    result = []
    for item in changed:
        reason = (
            "comparison_changed"
            if item["current_snapshot"] is not None
            and item["snapshot"].get("comparisons") != (item["current_snapshot"] or {}).get("comparisons")
            else "source_changed"
        )
        await conn.execute(
            (
                'update app.assessment_versions set operator_approved_by=null,operator_approved_at=null where '
                'id=%s::uuid and published_at is null'
            ),
            (str(item["original_version_id"]),),
        )
        result.append(
            await append_event(
                submission=item,
                event_type="invalidated",
                conn=conn,
                previous_event_id=str(item["last_event_id"]),
                source_ref=source_ref,
                reason=reason,
            )
        )
    return result
