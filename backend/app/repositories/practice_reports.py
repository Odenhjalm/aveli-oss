"""M04 persistence. All callers hold an outer transaction; no provider clients."""

from psycopg.types.json import Jsonb
from .practice_bookings import (
    one as one,
    many as many,
    lock as lock,
    now as now,
    subject as subject,
    command as command,
    record_command as record_command,
)


async def booking(conn, ref):
    return await one(
        conn,
        """select b.*,v.mode,v.duration_minutes,p.provider_given_name,
      rv.policy_kind,rv.minimum_unique_recipients,rv.required_duration_minutes,
      rv.policy_ref as qualification_policy_ref,rv.reflection_template_id
      from app.dpp_practice_bookings b
      join app.dpp_session_revisions v on v.id=b.session_revision_id
      join app.dpp_requirement_pins pin on pin.id=b.pin_id
      join app.dpp_requirement_versions rv on rv.id=pin.version_id
      left join app.dpp_booking_presentation_bodies p on p.booking_id=b.id where b.id=%s""",
        (ref,),
    )


async def lock_booking(conn, actor, row):
    await lock(
        conn,
        [actor, row["provider_subject_id"], row["recipient_subject_id"]],
        [row["family_id"]],
    )
    await conn.execute(
        "select id from app.dpp_qualification_rounds where id=%s for update",
        (row["round_id"],),
    )
    await conn.execute(
        "select id from app.dpp_requirement_pins where id=%s for update",
        (row["pin_id"],),
    )
    await conn.execute(
        "select id from app.dpp_practice_bookings where id=%s for update", (row["id"],)
    )
    return await booking(conn, row["id"])


async def latest_response(conn, booking_id):
    return await one(
        conn,
        "select * from app.dpp_response_events where booking_id=%s order by event_order desc limit 1",
        (booking_id,),
    )


async def latest_note(conn, event_id):
    # A13 body access is evaluated on every read, independently from A10 proof.
    # An absent retention policy never borrows the A12 twelve-month policy.
    return await one(
        conn,
        """select r.*,case when app.dpp_subject_active(r.author_subject_id)
      and not exists(select 1 from app.dpp_report_account_cutoffs c where c.subject_id=r.author_subject_id)
      and (p.retention_months is null or (p.anchor_code='first_saved_at' and clock_timestamp()<app.dpp_add_utc_months(
        (select min(n.saved_at) from app.dpp_response_note_revisions n where n.response_event_id=r.response_event_id),p.retention_months)))
      and not exists(select 1 from app.dpp_body_purge_events e where e.category='A13' and e.target_ref=r.response_event_id
        and (e.revision_ref is null or e.revision_ref=r.id)) then b.body end as body
      from app.dpp_response_note_revisions r join app.dpp_data_policies p on p.policy_ref=r.policy_ref
      left join app.dpp_response_note_bodies b on b.revision_id=r.id
      where r.response_event_id=%s order by r.revision desc limit 1""",
        (event_id,),
    )


async def template(conn, row):
    return await one(
        conn,
        "select * from app.dpp_reflection_templates where id=%s and family_id=%s",
        (row["reflection_template_id"], row["family_id"]),
    )


async def report(conn, booking_id):
    return await one(
        conn,
        "select * from app.dpp_practice_reports where booking_id=%s",
        (booking_id,),
    )


async def revision(conn, report_id, ref=None):
    return await one(
        conn,
        """select * from app.dpp_report_revisions where report_id=%s
      and (%s::uuid is null or id=%s) order by ordinal desc limit 1""",
        (report_id, ref, ref),
    )


async def field_policies(conn, t):
    return await many(
        conn,
        """select * from app.dpp_report_field_policies
      where template_id=%s and policy_ref=%s order by field_id for share""",
        (t["id"], t["policy_ref"]),
    )


async def live_report(conn, r, revision_id=None):
    return (
        await one(
            conn,
            """select app.dpp_subject_active(%s) and
      (app.dpp_report_whole_stop(%s) is null or clock_timestamp()<app.dpp_report_whole_stop(%s))
      and not exists(select 1 from app.dpp_report_erasure_orders e where e.report_id=%s
      and e.revision_id=%s and e.field_id is null and e.effective_at<=clock_timestamp()) as live""",
            (r["learner_subject_id"], r["id"], r["id"], r["id"], revision_id),
        )
    )["live"]


async def report_projection(conn, actor, r, rev, *, case=None):
    return (
        await one(
            conn,
            "select app.dpp_read_report_projection(%s,%s,%s,%s) as data",
            (actor, r["id"], rev["id"], case),
        )
    )["data"]


async def legacy_projection(conn, r, rev):
    # Explicit original-template adapter. Staff cannot call this. It shares the
    # substrate's current field/closure/erasure cutoffs without inventing A26 audit.
    body = await one(
        conn,
        "select variant_id from app.dpp_report_revision_bodies where revision_id=%s",
        (rev["id"],),
    )
    fields = await many(
        conn,
        """select f.field_id,f.value from app.dpp_report_field_bodies f
      join app.dpp_report_field_policies p on p.template_id=%s and p.policy_ref=%s
       and p.field_id=f.field_id and p.readable
      where f.revision_id=%s and (app.dpp_report_field_stop(%s,%s,f.field_id) is null
      or clock_timestamp()<app.dpp_report_field_stop(%s,%s,f.field_id)) order by f.field_ordinal""",
        (
            r["template_id"],
            r["policy_ref"],
            rev["id"],
            r["id"],
            rev["id"],
            r["id"],
            rev["id"],
        ),
    )
    return {"variant_id": body["variant_id"] if body else None, "fields": fields}


async def save_v2(conn, actor, b, payload, binding):
    return (
        await one(
            conn,
            "select app.dpp_save_report(%s,%s,%s,%s,%s,%s,%s) as id",
            (
                actor,
                b["id"],
                payload.command_id,
                "hmac-sha256:" + binding.hex(),
                payload.expected_revision,
                payload.variant_id,
                Jsonb(payload.answers),
            ),
        )
    )["id"]


async def relationships(conn, b):
    return await one(
        conn,
        """select
      exists(select 1 from app.course_families where id=%s and teacher_id=%s) as own_teacher,
      exists(select 1 from app.dpp_response_events e join app.dpp_practice_bookings x on x.id=e.booking_id
       where x.provider_subject_id=%s and x.recipient_subject_id=%s and x.family_id=%s
       and e.event_kind<>'withdraw' and e.session_received and e.session_satisfied and e.not_family_member
       and not exists(select 1 from app.dpp_response_events n where n.prior_event_id=e.id)) as mutual""",
        (
            b["family_id"],
            b["recipient_subject_id"],
            b["recipient_subject_id"],
            b["provider_subject_id"],
            b["family_id"],
        ),
    )
