from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
import json
from typing import Any, Mapping
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from psycopg.rows import dict_row

from ..config import settings
from . import diploma_owner_authority as authority, email_service, notification_service, swedish_time
from .email_renderer import render_assessment_notice_email
from .text_catalog_service import resolve_assessment_notice_text, assessment_notice_render_revision, _TEXTS_BY_BUNDLE

TYPE = "assessment_review"
EVENT_ROLES = {"requested": ("operator",), "withdrawn": ("operator",),
               "approved": ("teacher",), "returned": ("teacher",),
               "invalidated": ("operator", "teacher")}


def binding_payload() -> dict[str, Any]:
    result = asdict(authority._approved_binding())
    result["subject_user_id"] = str(result["subject_user_id"])
    return result


async def review_recipient_subject_ids(*, family_ids: list[str], conn: Any) -> list[str]:
    """Discovery only: caller sorts the union with its actor before any row lock."""
    subjects: set[str] = set()
    try:
        subjects.add(binding_payload()["subject_user_id"])
    except authority.DiplomaOwnerAuthorityError:
        pass
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select teacher_id::text from app.course_families where id=any(%s::uuid[])", (family_ids,))
        subjects.update(row["teacher_id"] for row in await cur.fetchall())
        await cur.execute("""select n.user_id::text, n.payload_json from app.notifications n
            where n.type=%s and n.payload_json->>'family_id'=any(%s::text[])""", (TYPE, family_ids))
        for row in await cur.fetchall():
            subjects.add(row["user_id"])
            subjects.update(row["payload_json"].get("recipients", {}))
    return sorted(subjects)


def target_for(payload: Mapping[str, Any], role: str) -> str:
    if role == "operator":
        path = "/admin/assessments"
    else:
        path = "/teacher/editor/assessments/" + str(UUID(str(payload["course_id"])))
    query = urlencode({"assessment_id": payload["assessment_id"], "version": payload["version"],
                       "submission_id": payload["submission_id"]})
    return path + "?" + query


def absolute_url(target: str) -> str:
    base = str(settings.frontend_base_url or "").rstrip("/")
    parsed = urlsplit(base)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("assessment_notice_url_invalid")
    if not target.startswith(("/admin/assessments?", "/teacher/editor/assessments/")):
        raise ValueError("assessment_notice_target_invalid")
    return base + "/#" + target


async def create_review_event_intents(*, event: dict, submission: dict, conn: Any) -> list[dict]:
    event_type = event["event_type"]
    if event_type not in EVENT_ROLES:
        return []
    snapshot = submission["snapshot"]
    family_id = str(snapshot["assessment"]["course_family_id"])
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select id::text,name,teacher_id::text from app.course_families where id=%s::uuid", (family_id,)
        )
        family = await cur.fetchone()
        if not family:
            raise ValueError("review_family_missing")
        if event_type == "requested":
            binding = json.loads(event["source_ref"])
            if binding != binding_payload():
                raise ValueError("review_recipient_binding_changed")
            # Recipient availability does not erase the review command. The
            # fixed subject remains the addressee; handoff records a concrete
            # account/permission suppression if it cannot receive the event.
        else:
            await cur.execute("""select payload_json from app.notifications where type=%s
                and payload_json->>'submission_id'=%s and payload_json->>'event_type'='requested'
                order by id limit 1""", (TYPE, str(submission["id"])))
            original = await cur.fetchone()
            if not original:
                raise ValueError("review_recipient_binding_missing")
            binding = original["payload_json"]["reviewer_binding"]
    recipients: dict[str, list[str]] = {}
    for role in EVENT_ROLES[event_type]:
        subject_id = binding["subject_user_id"] if role == "operator" else str(family["teacher_id"])
        recipients.setdefault(subject_id, []).append(role)
    courses = snapshot.get("courses") or []
    if not courses:
        raise ValueError("review_target_course_missing")
    common = {
        "review_event_id": str(event["id"]),
        "submission_id": str(submission["id"]),
        "assessment_id": str(submission["original_assessment_id"]),
        "family_id": family_id,
        "course_id": str(courses[-1]["id"]),
        "version": int(snapshot["version"]["version"]),
        "event_type": event_type,
        "family_name": str(family["name"]),
        "occurred_at": event["occurred_at"].isoformat()
        if isinstance(event["occurred_at"], datetime)
        else event["occurred_at"],
        "reviewer_binding": binding,
        "recipients": recipients,
    }
    results = []
    for subject_id in sorted(recipients):
        payload = {**common, "recipient_roles": recipients[subject_id]}
        result = await notification_service.create_notification(
            user_id=subject_id,
            type=TYPE,
            payload=payload,
            dedup_key=f"assessment-review:{event['id']}:{subject_id}:email",
            conn=conn,
        )
        results.append(result.notification)
    return results


async def check_delivery_authority(*, conn: Any, delivery: Mapping[str, Any], lock: bool,
                                   projection_role: str | None = None) -> str | None:
    """Current authority, not current event state. Never redirects an old recipient.

    The dispatcher reserves protocol and recipient first; domain checks precede
    delivery FOR UPDATE. A role overlap must still satisfy at least its bound role.
    """
    payload = delivery["payload_json"]
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            (
                'select e.event_type,s.original_assessment_id::text,s.original_version_id::text,r.source_ref as '
                "reviewer_source,s.snapshot #>> '{courses,-1,id}' as target_course_id\n"
                '            from app.assessment_review_events e join app.assessment_review_submissions s on '
                's.id=e.submission_id\n'
                "            join app.assessment_review_events r on r.submission_id=s.id and r.event_type='requested'\n"
                '            where e.id=%s::uuid and s.id=%s::uuid'
            ),
            (payload["review_event_id"], payload["submission_id"]),
        )
        event = await cur.fetchone()
        if (
            not event
            or event["event_type"] != payload["event_type"]
            or event["original_assessment_id"] != payload["assessment_id"]
            or event["target_course_id"] != payload["course_id"]
        ):
            return "permission_revoked"
        try:
            if json.loads(event["reviewer_source"]) != payload["reviewer_binding"]:
                return "permission_revoked"
        except (ValueError, TypeError):
            return "permission_revoked"
        if payload["recipients"].get(delivery["user_id"]) != payload["recipient_roles"]:
            return "permission_revoked"
        await cur.execute(
            "select teacher_id::text from app.course_families where id=%s::uuid" + (" for share" if lock else ""),
            (payload["family_id"],),
        )
        family = await cur.fetchone()
        await cur.execute(
            "select role::text,deletion_state::text from app.auth_subjects where user_id=%s::uuid",
            (delivery["user_id"],),
        )
        actor = await cur.fetchone()
        active = actor and actor["deletion_state"] == "active"
        teacher_ok = (
            active
            and actor["role"] in {"teacher", "admin"}
            and family
            and family["teacher_id"] == delivery["user_id"]
            and "teacher" in payload["recipient_roles"]
        )
        if teacher_ok:
            await cur.execute(
                "select teacher_id::text from app.courses where id=%s::uuid" + (" for share" if lock else ""),
                (payload["course_id"],),
            )
            target_course = await cur.fetchone()
            teacher_ok = target_course and target_course["teacher_id"] == delivery["user_id"]
        operator_ok = False
        if "operator" in payload["recipient_roles"]:
            try:
                current = binding_payload()
                await cur.execute(
                    "select role::text,deletion_state::text from app.auth_subjects where user_id=%s::uuid",
                    (delivery["user_id"],),
                )
                actor = await cur.fetchone()
                operator_ok = (
                    current == payload["reviewer_binding"]
                    and current["subject_user_id"] == delivery["user_id"]
                    and actor
                    and actor["role"] == "admin"
                    and actor["deletion_state"] == "active"
                )
            except authority.DiplomaOwnerAuthorityError:
                pass
        # For an overlap, the frozen link is the operator route. Losing that
        # authority cannot be hidden by the remaining teacher role.
        if projection_role is not None:
            # Mail uses one link, while each work view retains the event for
            # the recipient's still-authorized role independently of transport.
            allowed = projection_role in payload["recipient_roles"] and (
                operator_ok if projection_role == "operator" else teacher_ok
            )
        else:
            allowed = operator_ok if "operator" in payload["recipient_roles"] else teacher_ok
        return None if allowed else "permission_revoked"


async def compose_notification_email(cur: Any, delivery: Mapping[str, Any]) -> dict:
    payload = delivery["payload_json"]
    await cur.execute("select email from auth.users where id=%s::uuid", (delivery["user_id"],))
    identity = await cur.fetchone()
    address = str((identity or {}).get("email") or "").strip()
    if not address:
        raise ValueError("address_missing")
    roles = payload["recipient_roles"]
    role = "operator" if "operator" in roles else "teacher"
    url = absolute_url(target_for(payload, role))
    instant = datetime.fromisoformat(payload["occurred_at"])
    moment = (
        f"{swedish_time.format_swedish_date_with_year(instant)} kl. "
        f"{swedish_time.format_swedish_clock(instant).replace(':', '.')} "
        f"({swedish_time.SWEDISH_TIMEZONE_NAME})"
    )
    args = {"familj": payload["family_name"], "version": str(payload["version"]), "handelse_tid": moment, "url": url}
    prefix = f"assessment.review_notice.{payload['event_type']}"
    texts = {
        field: resolve_assessment_notice_text(text_id=f"{prefix}.{field}", message_args=args)
        for field in ("subject", "body", "cta")
    }
    rendered = render_assessment_notice_email(
        subject=texts["subject"],
        body=texts["body"],
        cta_label=texts["cta"],
        action_url=url,
        logo_url=email_service.resolve_email_logo_url(),
    )
    return {
        "to": [address],
        "subject": rendered.subject,
        "text": rendered.text_body,
        "html": rendered.html_body,
        "render_revision": assessment_notice_render_revision(event_type=payload["event_type"], review=True),
    }


async def review_notices(*, assessment_id: str, actor_user_id: str, role: str, conn: Any) -> list[dict]:
    role = "teacher" if role in {"studio", "teacher"} else "operator"
    bundle = "assessment.studio.v1" if role == "teacher" else "assessment.operator.v1"
    prefix = "assessment.studio" if role == "teacher" else "assessment.operator"
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """select user_id::text,payload_json from app.notifications where type=%s and user_id=%s::uuid
            and payload_json->>'assessment_id'=%s order by created_at desc,id desc limit 50""",
            (TYPE, actor_user_id, assessment_id),
        )
        rows = list(await cur.fetchall())
    result = []
    for row in rows:
        payload = row["payload_json"]
        if role not in payload["recipient_roles"] or await check_delivery_authority(
            conn=conn, delivery=row, lock=False, projection_role=role
        ):
            continue
        text_id = f"{prefix}.review_notice.{payload['event_type']}"
        args = {"familj": payload["family_name"], "version": payload["version"]}
        result.append(
            {
                "event_id": payload["review_event_id"],
                "submission_id": payload["submission_id"],
                "event_type": payload["event_type"],
                "occurred_at": payload["occurred_at"],
                "presentation": {
                    "message": _TEXTS_BY_BUNDLE[bundle][text_id].format(**args),
                    "message_text_id": text_id,
                    "message_args": args,
                },
                "target": target_for(payload, role),
            }
        )
    return result
