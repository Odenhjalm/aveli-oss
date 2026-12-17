from __future__ import annotations

from typing import Any, Mapping
from psycopg.rows import dict_row

from ..db import pool
from ..repositories import assessments, courses
from . import dpp_email_delivery_policy, email_service, notification_service
from .email_renderer import render_assessment_notice_email
from .text_catalog_service import resolve_assessment_notice_text

TYPE = "assessment_teacher_notice"
ENABLED = False


async def _record(*, conn: Any, notice_type: str, row: Mapping[str, Any]) -> bool:
    payload = {
        "notice_type": notice_type,
        **{
            key: str(row[key])
            for key in (
                "course_id",
                "lesson_id",
                "teacher_id",
                "version_id",
                "family_id",
                "course_title",
                "lesson_title",
            )
        },
        "version": int(row["version"]),
    }
    identity = payload["lesson_id"] if notice_type == "empty_lesson" else payload["version_id"]
    key = f"assessment-teacher-notice:{notice_type}:{identity}"
    # A later poll cannot change the already fixed teacher or titles. Domain
    # uniqueness is the row, while ordinary create checks exact competing writes.
    async with conn.cursor() as cur:
        await cur.execute("select 1 from app.notifications where dedup_key=%s", (key,))
        if await cur.fetchone():
            return False
    result = await notification_service.create_notification(
        user_id=payload["teacher_id"], type=TYPE, payload=payload, dedup_key=key, conn=conn
    )
    return result.created


async def record_retirement_notices(*, conn: Any, lesson_id: str, version_ids: list[str]) -> int:
    """Caller has reserved subjects/families; call before deleting lesson facts."""
    if not version_ids:
        return 0
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("""select l.id::text as lesson_id,l.lesson_title,
             c.id::text as course_id,c.title as course_title,f.teacher_id::text,
             v.id::text as version_id,v.version,f.id::text as family_id
             from app.lessons l join app.courses c on c.id=l.course_id
             join app.assessment_versions v on v.id=any(%s::uuid[])
             join app.assessments a on a.id=v.assessment_id
             join app.course_families f on f.id=a.course_family_id
             join app.assessment_version_retirements r on r.version_id=v.id and r.retired_lesson_id=l.id
             where l.id=%s::uuid order by v.id""", (version_ids, lesson_id))
        rows = list(await cur.fetchall())
    if len(rows) != len(set(version_ids)):
        raise ValueError("teacher_notice_retirement_source_missing")
    return sum([await _record(conn=conn, notice_type="version_retired", row=row) for row in rows])


async def run_once(*, limit: int = 50) -> int:
    """Bounded notice producer. Uses gate's canonical empty-content predicate.

    Uses the same canonical empty-content fact as the learner gate. Completion
    still removes an individual's obstacle; it does not repair the empty source
    for the next learner. The scan needs no enrollment and stores no learner.
    """
    if not ENABLED or dpp_email_delivery_policy.delivery_paused(TYPE):
        return 0
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("select app.assessment_lock_protocol()")
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    (
                        'select distinct on (l.id) l.id::text as lesson_id,l.lesson_title,\n'
                        '                    c.id::text as course_id,c.title as course_title,f.teacher_id::text,\n'
                        '                    v.id::text as version_id,v.version,f.id::text as family_id\n'
                        '                    from app.lessons l join app.courses c on c.id=l.course_id\n'
                        '                    left join app.lesson_contents lc on lc.lesson_id=l.id\n'
                        '                    join app.assessment_versions v on l.id=any(v.lesson_ids)\n'
                        '                    join app.assessments a on a.id=v.assessment_id\n'
                        '                    join app.course_families f on f.id=a.course_family_id\n'
                        "                    where v.published_at is not null and a.status::text<>'retired'\n"
                        '                    and not exists(select 1 from app.assessment_version_retirements r where '
                        'r.version_id=v.id)\n'
                        '                    and v.version=(select max(p.version) from app.assessment_versions p where '
                        'p.assessment_id=a.id and p.published_at is not null)\n'
                        '                    and (lc.lesson_id is null or case when '
                        "jsonb_typeof(lc.content_document->'blocks')='array'\n"
                        "                        then jsonb_array_length(lc.content_document->'blocks')=0 else true "
                        'end)\n'
                        '                    and not exists(select 1 from app.notifications n where '
                        "n.dedup_key='assessment-teacher-notice:empty_lesson:'||l.id::text)\n"
                        '                    order by l.id,v.id limit %s'
                    ),
                    (max(1, int(limit)),),
                )
                candidates = list(await cur.fetchall())
                # Sorted early subject reservation, then course/content locks.
                subjects = sorted({row["teacher_id"] for row in candidates})
                await cur.execute(
                    "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) order by user_id for share",
                    (subjects,),
                )
                await cur.fetchall()
                families = sorted({row["family_id"] for row in candidates})
                # Core course/lesson/content reservation precedes family
                # serialization, matching the source CAS and publication paths.
                await cur.execute(
                    "select id from app.courses where id=any(%s::uuid[]) order by id for share",
                    (sorted({row["course_id"] for row in candidates}),),
                )
                await cur.fetchall()
                await cur.execute(
                    "select id from app.lessons where id=any(%s::uuid[]) order by id for share",
                    ([row["lesson_id"] for row in candidates],),
                )
                await cur.fetchall()
                await cur.execute(
                    (
                        'select lesson_id from app.lesson_contents where lesson_id=any(%s::uuid[]) order by lesson_id '
                        'for share'
                    ),
                    ([row["lesson_id"] for row in candidates],),
                )
                await cur.fetchall()
                await courses._acquire_course_family_locks(conn, families)
                await courses._lock_assessment_family_protocols(conn, families)
            empty = set(
                await assessments.list_empty_lessons(lesson_ids=[row["lesson_id"] for row in candidates], conn=conn)
            )
            count = 0
            for row in candidates:
                if row["lesson_id"] not in empty:
                    continue
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        (
                            'select l.id::text as lesson_id,l.lesson_title,c.id::text as course_id,c.title as '
                            'course_title,\n'
                            '                        f.teacher_id::text,f.id::text as family_id,v.id::text as '
                            'version_id,v.version\n'
                            '                        from app.lessons l join app.courses c on c.id=l.course_id\n'
                            '                        join app.assessment_versions v on v.id=%s::uuid and '
                            'l.id=any(v.lesson_ids)\n'
                            '                        join app.assessments a on a.id=v.assessment_id join '
                            'app.course_families f on f.id=a.course_family_id\n'
                            "                        where l.id=%s::uuid and a.status::text<>'retired' and "
                            'v.published_at is not null\n'
                            '                        and not exists(select 1 from app.assessment_version_retirements r '
                            'where r.version_id=v.id)\n'
                            '                        and v.version=(select max(p.version) from app.assessment_versions '
                            'p where p.assessment_id=a.id and p.published_at is not null)'
                        ),
                        (row["version_id"], row["lesson_id"]),
                    )
                    current = await cur.fetchone()
                if current and current["teacher_id"] in subjects and current["family_id"] in families:
                    count += await _record(conn=conn, notice_type="empty_lesson", row=current)
            return count


def compose_texts(payload: Mapping[str, Any]) -> dict[str, str]:
    args = {"kurs": payload["course_title"], "lektion": payload["lesson_title"], "n": str(payload["version"])}
    return {
        field: resolve_assessment_notice_text(
            text_id=f"assessment.teacher_notice.{payload['notice_type']}.{field}", message_args=args
        )
        for field in ("subject", "body")
    }


async def compose_notification_email(cur: Any, delivery: Mapping[str, Any]) -> dict:
    payload = delivery["payload_json"]
    await cur.execute(
        """select u.email,s.role::text,s.deletion_state::text,f.teacher_id::text as teacher_id
        from app.auth_subjects s join auth.users u on u.id=s.user_id
        left join app.course_families f on f.id=%s::uuid where s.user_id=%s::uuid""",
        (payload["family_id"], delivery["user_id"]),
    )
    row = await cur.fetchone()
    if not row or row["deletion_state"] != "active":
        raise ValueError("account_inactive")
    if (
        row["role"] not in {"teacher", "admin"}
        or row["teacher_id"] != delivery["user_id"]
        or payload["teacher_id"] != delivery["user_id"]
    ):
        raise ValueError("permission_revoked")
    if not str(row["email"] or "").strip():
        raise ValueError("address_missing")
    texts = compose_texts(payload)
    rendered = render_assessment_notice_email(
        subject=texts["subject"], body=texts["body"], logo_url=email_service.resolve_email_logo_url()
    )
    return {"to": [row["email"]], "subject": rendered.subject, "text": rendered.text_body, "html": rendered.html_body}


async def deliver_email_for_notification(
    cur: Any, delivery: Mapping[str, Any], **kwargs: Any
) -> tuple[str, str | None]:
    if dpp_email_delivery_policy.delivery_paused(TYPE):
        return "deferred", dpp_email_delivery_policy.PAUSED_REASON
    if not ENABLED:
        return "deferred", None
    try:
        composed = await compose_notification_email(cur, delivery)
    except ValueError as exc:
        return "suppressed", str(exc)
    try:
        await email_service.send_email(
            purpose=TYPE,
            conn=cur.connection,
            to_email=composed["to"][0],
            subject=composed["subject"],
            text_body=composed["text"],
            html_body=composed["html"],
            required=True,
        )
    except email_service.EmailDeliveryPaused as exc:
        return "deferred", exc.code
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        return "failed", exc.code
    return "sent", None
