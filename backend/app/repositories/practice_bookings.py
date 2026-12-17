
from psycopg.rows import dict_row


class PracticeSourceUnavailable(RuntimeError):
    pass


async def one(conn, sql, params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchone()


async def many(conn, sql, params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchall()


async def lock(conn, subjects, families=()):
    await conn.execute(
        "select app.dpp_lock_subjects(%s::uuid[])", (sorted(set(map(str, subjects))),)
    )
    if families:
        await conn.execute(
            "select app.dpp_lock_families(%s::uuid[])",
            (sorted(set(map(str, families))),),
        )


async def subject(conn, actor):
    return await one(
        conn,
        "select user_id, role::text, deletion_state::text from app.auth_subjects where user_id=%s",
        (actor,),
    )


async def command(conn, actor, command_id):
    return await one(
        conn,
        "select * from app.dpp_commands where actor_subject_id=%s and command_id=%s",
        (actor, command_id),
    )


async def record_command(
    conn, actor, command_id, operation, family, target, binding, outcome, result
):
    await conn.execute(
        """insert into app.dpp_commands
      (actor_subject_id,command_id,domain,operation,family_id,target_ref,binding_kind,protected_binding,outcome_code,result_ref)
      values(%s,%s,'practice',%s,%s,%s,'keyed_hmac_sha256',%s,%s,%s)""",
        (actor, command_id, operation, family, target, binding, outcome, result),
    )


async def now(conn):
    return (await one(conn, "select clock_timestamp() as instant"))["instant"]


async def contact(conn, actor, revision=None):
    return await one(
        conn,
        """select r.*, b.phone, b.provider_given_name from app.dpp_contact_revisions r
      left join app.dpp_contact_bodies b on b.revision_id=r.id
      where r.provider_subject_id=%s and r.id=coalesce(%s::uuid,
        (select revision_id from app.dpp_contact_heads where provider_subject_id=%s))""",
        (actor, revision, actor),
    )


async def contact_policy(conn):
    # Never guess a retention period or silently use the report policy for contact.
    return await one(
        conn,
        "select policy_ref from app.dpp_data_policies where category='contact' order by approved_at desc,policy_ref desc limit 1",
    )


async def save_contact(conn, actor, revision_id, policy_ref, name, phone):
    await conn.execute(
        """insert into app.dpp_contact_revisions(id,provider_subject_id,revision,policy_ref)
      select %s,%s,coalesce(max(revision),0)+1,%s from app.dpp_contact_revisions where provider_subject_id=%s""",
        (revision_id, actor, policy_ref, actor),
    )
    await conn.execute(
        "insert into app.dpp_contact_bodies(revision_id,phone,provider_given_name) values(%s,%s,%s)",
        (revision_id, phone, name),
    )
    await conn.execute(
        """insert into app.dpp_contact_heads(provider_subject_id,revision_id) values(%s,%s)
      on conflict(provider_subject_id) do update set revision_id=excluded.revision_id""",
        (actor, revision_id),
    )


async def lock_round(conn, actor, family, round_id):
    return await one(
        conn,
        """select r.* from app.dpp_qualification_rounds r
      where id=%s and subject_id=%s and family_id=%s for update""",
        (round_id, actor, family),
    )


async def issued_round(conn, round_id):
    return await one(
        conn,
        """select c.id,c.status::text from app.dpp_issuance_bindings i
      join app.credentials c on c.id=i.credential_id where i.round_id=%s""",
        (round_id,),
    )


async def active_family_credential(conn, actor, family):
    return await one(
        conn,
        """select c.id,ev.id as event_id from app.credentials c
      join app.credential_events ev on ev.credential_id=c.id and ev.event::text='issued'
      where c.user_id=%s and c.course_family_id=%s and c.status::text='active'
      order by ev.id limit 1""",
        (actor, family),
    )


async def current_link(conn, actor, family, round_id):
    return await one(
        conn,
        """select * from app.dpp_practice_links where provider_subject_id=%s and family_id=%s
      and round_id=%s order by (revoked_at is null) desc,issued_at desc,id desc limit 1""",
        (actor, family, round_id),
    )


async def link(conn, link_id):
    return await one(
        conn, "select * from app.dpp_practice_links where id=%s", (link_id,)
    )


async def save_link(
    conn, link_id, actor, family, round_id, digest, issued_at, expires_at, predecessor
):
    await conn.execute(
        """update app.dpp_practice_links set revoked_at=clock_timestamp()
      where provider_subject_id=%s and family_id=%s and revoked_at is null""",
        (actor, family),
    )
    await conn.execute(
        """insert into app.dpp_practice_links(id,provider_subject_id,family_id,round_id,token_digest,issued_at,expires_at,predecessor_id)
      values(%s,%s,%s,%s,%s,%s,%s,%s)""",
        (link_id, actor, family, round_id, digest, issued_at, expires_at, predecessor),
    )


async def revoke_link(conn, link_id):
    await conn.execute(
        "update app.dpp_practice_links set revoked_at=clock_timestamp() where id=%s and revoked_at is null",
        (link_id,),
    )


async def session_revision(conn, actor, family, round_id, pin_id, version_id, duration):
    row = await one(
        conn,
        """select v.id from app.dpp_practice_sessions s
      join app.dpp_session_revisions v on v.session_id=s.id
      where s.provider_subject_id=%s and s.family_id=%s and s.round_id=%s and s.pin_id=%s
      and v.mode='practice' order by v.revision desc limit 1""",
        (actor, family, round_id, pin_id),
    )
    if row:
        return row["id"]
    session = await one(
        conn,
        """insert into app.dpp_practice_sessions(provider_subject_id,family_id,round_id,pin_id)
      values(%s,%s,%s,%s) returning id""",
        (actor, family, round_id, pin_id),
    )
    row = await one(
        conn,
        """insert into app.dpp_session_revisions(session_id,revision,mode,title,method_version_id,duration_minutes,practice_price_minor)
      select %s,1,'practice',name,%s,%s,0 from app.course_families where id=%s returning id""",
        (session["id"], version_id, duration, family),
    )
    return row["id"]


async def create_slot(conn, ref, revision, start, end, local_start, zone, offset):
    await conn.execute(
        """insert into app.dpp_practice_slots(id,session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes)
      values(%s,%s,%s,%s,%s,%s,%s)""",
        (ref, revision, start, end, local_start, zone, offset),
    )


_SLOT = """select sl.*, s.provider_subject_id,s.family_id,s.round_id,s.pin_id,v.duration_minutes,v.mode,
  exists(select 1 from app.dpp_practice_bookings b where b.slot_id=sl.id and b.status='accepted') as booked
  from app.dpp_practice_slots sl join app.dpp_session_revisions v on v.id=sl.session_revision_id
  join app.dpp_practice_sessions s on s.id=v.session_id"""


async def slot(conn, ref, locked=False):
    return await one(
        conn,
        _SLOT + " where sl.id=%s" + (" for update of sl" if locked else ""),
        (ref,),
    )


async def slots(conn, actor, family, round_id, after=None, only_available=False):
    params = [actor, family, round_id]
    query = (
        _SLOT
        + " where s.provider_subject_id=%s and s.family_id=%s and s.round_id=%s and v.mode='practice'"
    )
    if only_available:
        query += " and sl.withdrawn_at is null and sl.starts_at>clock_timestamp() and not exists(select 1 from app.dpp_practice_bookings b where b.slot_id=sl.id and b.status='accepted')"
    if after:
        query += " and (sl.starts_at,sl.id)>(%s::timestamptz,%s::uuid)"
        params.extend(after)
    return await many(conn, query + " order by sl.starts_at,sl.id limit 51", params)


async def withdraw_slot(conn, ref):
    await conn.execute(
        "update app.dpp_practice_slots set withdrawn_at=clock_timestamp() where id=%s and withdrawn_at is null",
        (ref,),
    )


# A reservation (alias r) that may be ended: its 30 minutes are over, and no paid booking still
# holds its time. A paid booking that is not refunded keeps its reservation active for good,
# because the reservation's two time claims are all that holds the paid hour against a practice
# booking (dpp_guard_booking knows no paid bookings). The lists and dpp_guard_reservation use
# the same test for a free time.
def paid_holds_time(b: str = "b") -> str:
    return (f"not exists(select from app.dpp_booking_adjustment ha where ha.booking_id={b}.id and ha.event_kind='refund') "
            f"and not exists(select from app.dpp_refund_requests hq where hq.booking_id={b}.id) "
            # A dispute lost on the whole price frees the hour too (slot 0216).
            f"and not exists(select from app.dpp_session_disputes hd join app.dpp_dispute_outcomes ho using (dispute_ref) "
            f"join app.dpp_price_snapshot hs on hs.reservation_id={b}.reservation_id "
            f"where hd.booking_id={b}.id and ho.outcome='lost' and ho.credited_ore>=hs.gross_ore)")


def seller_debt_stopped(seller: str) -> str:
    """SV 12.3 (slot 0214): the seller (SQL expression) has a requested debt past its due date that is still open,
    neither reversed nor written off. dpp_guard_seller_debt_stop refuses a new price snapshot by the same test."""
    return (f"exists(select from app.dpp_seller_debt_requests dq where dq.seller={seller} and dq.due_at<=clock_timestamp() "
            "and not exists(select from app.dpp_reversal_attempts da where da.booking_id=dq.booking_id and da.outcome='created') "
            "and not exists(select from app.dpp_seller_debt_writeoffs dw where dw.booking_id=dq.booking_id))")


LAPSED_RESERVATION = (
    "not app.company_session_holds_time(r.id) and "
    "r.state='active' and r.expires_at<=clock_timestamp() and not exists("
    "select from app.dpp_paid_booking b where b.reservation_id=r.id and " + paid_holds_time("b") + ")"
)


def company_time_conflict(subject: str) -> str:
    """A legacy offer cannot advertise a performer who holds a company reservation or booking."""
    return f"""exists(select from app.dpp_participant_time_claims claim
        join app.dpp_reservations r on r.id=claim.reservation_id
        join app.company_session_purchases purchase on purchase.reservation_id=r.id
        where claim.active and claim.subject_id={subject}
          and tstzrange(claim.starts_at,claim.ends_at,'[)') && tstzrange(sl.starts_at,sl.ends_at,'[)')
          and not ({LAPSED_RESERVATION}))"""


async def expire_reservations(conn, subjects):
    # Caller already holds every affected account; do not discover/lock a new one
    # under a slot lock. Account-set expansion is handled by the service first.
    scope = "r.provider_subject_id=any(%s::uuid[]) and r.recipient_subject_id=any(%s::uuid[])"
    # The rows are locked before the paid-booking test is read: a conversion in flight commits first.
    await conn.execute(
        "select 1 from app.dpp_reservations r where r.state='active' and r.expires_at<=clock_timestamp() "
        f"and {scope} for update of r",
        (subjects, subjects),
    )
    await conn.execute(
        f"update app.dpp_reservations r set state='expired',terminal_at=clock_timestamp() where {LAPSED_RESERVATION} and {scope}",
        (subjects, subjects),
    )


async def reservation_subjects(conn, subjects):
    rows = await many(
        conn,
        """select provider_subject_id,recipient_subject_id from app.dpp_reservations
      where state='active'
      and (provider_subject_id=any(%s::uuid[]) or recipient_subject_id=any(%s::uuid[]))""",
        (subjects, subjects),
    )
    return {str(v) for row in rows for v in row.values()}


async def create_booking(conn, ref, recipient, sl, link_id, previous, at):
    await conn.execute(
        """insert into app.dpp_practice_bookings(id,provider_subject_id,recipient_subject_id,family_id,round_id,pin_id,
      session_revision_id,slot_id,link_id,starts_at,ends_at,accepted_at,previous_booking_id)
      values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            ref,
            sl["provider_subject_id"],
            recipient,
            sl["family_id"],
            sl["round_id"],
            sl["pin_id"],
            sl["session_revision_id"],
            sl["id"],
            link_id,
            sl["starts_at"],
            sl["ends_at"],
            at,
            previous,
        ),
    )


async def capture_contact(conn, booking_id, contact):
    await conn.execute(
        """insert into app.dpp_booking_presentations(booking_id,contact_revision_id,policy_ref)
      values(%s,%s,%s)""",
        (booking_id, contact["id"], contact["policy_ref"]),
    )
    await conn.execute(
        """insert into app.dpp_booking_presentation_bodies(booking_id,revision_id,provider_given_name)
      values(%s,%s,%s)""",
        (booking_id, contact["id"], contact["provider_given_name"]),
    )


async def capture_admission(
    conn, booking_id, actor, membership, tier, family, policy, at
):
    from ..utils.membership_status import is_membership_row_active

    source_ref = membership["membership_id"]
    source_kind = "free" if tier == "free" else "membership"
    if membership.get("education_credit_recorded") and not is_membership_row_active(
        membership, now=at
    ):
        source = await one(
            conn,
            "select id from app.education_membership_credits where user_id=%s order by user_sequence limit 1",
            (actor,),
        )
        if source is None:
            raise PracticeSourceUnavailable("practice_membership_source_unavailable")
        source_ref = source["id"]
        source_kind = "canonical_entitlement"
    admission = await one(
        conn,
        """insert into app.dpp_recipient_admissions(booking_id,recipient_subject_id,checkpoint,checked_at,
      account_active,membership_source_ref,membership_source_kind,source_authority_ref)
      values(%s,%s,'accept',%s,true,%s,%s,'membership_access.membership_tier_from_row') returning id""",
        (booking_id, actor, at, source_ref, source_kind),
    )
    who = await subject(conn, actor)
    if who["role"] == "teacher":
        await conn.execute(
            """insert into app.dpp_recipient_qualifications(admission_id,policy_ref,branch,teacher_subject_id,role_observed,source_checked_at)
          values(%s,%s,'teacher',%s,'teacher',%s)""",
            (admission["id"], policy, actor, at),
        )
    cred = await active_family_credential(conn, actor, family)
    if cred:
        await conn.execute(
            """insert into app.dpp_recipient_qualifications(admission_id,policy_ref,branch,credential_id,credential_event_id,source_checked_at)
          values(%s,%s,'diploma_peers',%s,%s,%s)""",
            (admission["id"], policy, cred["id"], cred["event_id"], at),
        )


_BOOKING = """select b.*, bv.mode, p.provider_given_name, pr.display_name as recipient_display_name,
  exists(select 1 from app.dpp_response_events e where e.booking_id=b.id) as has_response,
  (select rr.id from app.dpp_response_receipts rr where rr.booking_id=b.id and rr.actor_subject_id=b.recipient_subject_id
   order by rr.recorded_at desc,rr.id desc limit 1) as receipt_id
  from app.dpp_practice_bookings b join app.dpp_session_revisions bv on bv.id=b.session_revision_id and bv.mode='practice'
  left join app.dpp_booking_presentation_bodies p on p.booking_id=b.id
  left join app.profiles pr on pr.user_id=b.recipient_subject_id
  and exists(select 1 from app.auth_subjects live where live.user_id=pr.user_id and live.deletion_state::text='active')"""


async def booking(conn, actor, ref, locked=False):
    return await one(
        conn,
        _BOOKING
        + " where b.id=%s and %s in (b.provider_subject_id,b.recipient_subject_id)"
        + (" for update of b" if locked else ""),
        (ref, actor),
    )


async def booking_terms_receipt(conn, booking_ref, recipient):
    """Read the recipient's immutable acceptance. Legacy 'recorded' rows carry no terms."""
    return await one(
        conn,
        """select b.id as booking_ref, b.starts_at, b.ends_at,
               c.command_id, c.recorded_at as accepted_at, c.outcome_code
           from app.dpp_practice_bookings b
           join app.dpp_commands c on c.result_ref=b.id and c.actor_subject_id=b.recipient_subject_id
                and c.family_id=b.family_id and c.target_ref=b.link_id
           where b.id=%s and b.recipient_subject_id=%s
             and c.domain='practice' and c.operation='booking_accept' and c.outcome_code<>'recorded'""",
        (booking_ref, recipient),
    )


async def bookings(conn, actor, after=None):
    query = _BOOKING + " where %s in (b.provider_subject_id,b.recipient_subject_id)"
    params = [actor]
    if after:
        query += " and (b.starts_at,b.id)>(%s::timestamptz,%s::uuid)"
        params.extend(after)
    return await many(conn, query + " order by b.starts_at,b.id limit 51", params)


async def cancel(conn, ref, actor):
    await conn.execute(
        "update app.dpp_practice_bookings set status='cancelled',cancelled_at=clock_timestamp(),cancelled_by_subject_id=%s where id=%s and status='accepted'",
        (actor, ref),
    )


async def family_name(conn, family):
    row = await one(conn, "select name from app.course_families where id=%s", (family,))
    return row["name"] if row else None
