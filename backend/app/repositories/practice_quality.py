"""Text-free post-issuance projections. No report, note, contact or grant writes."""
from . import diploma_requirements as requirements
from .practice_bookings import many, one


async def reader_admitted(conn, actor):
    row = await one(conn, """
        select exists(
          select 1 from app.auth_subjects s
          join app.dpp_quality_grant_events g on g.recipient_subject_id=s.user_id
            and g.scope='practice_quality_read'
          where s.user_id=%s and s.deletion_state::text='active' and s.role::text='admin'
            and g.event_kind='grant' and g.previous_event_id is null
            and g.signer_authority_ref='person:owner' and btrim(g.signed_decision_ref)<>''
            and g.decided_at<=g.recorded_at and g.recorded_at<=statement_timestamp()
            and not exists(select 1 from app.dpp_quality_grant_events r
              where r.event_kind='revoke' and (r.grant_ref=g.grant_ref or r.previous_event_id=g.id))
        ) as admitted
    """, (actor,))
    return bool(row and row["admitted"])


async def list_ids(conn, after):
    query = """select i.credential_id as id, i.frozen_at as starts_at
               from app.dpp_issuance_bindings i"""
    params = ()
    if after:
        query += " where (i.frozen_at,i.credential_id)>(%s::timestamptz,%s::uuid)"
        params = after
    return await many(conn, query + " order by i.frozen_at,i.credential_id limit 51", params)


async def issued(conn, credential):
    return await one(conn, "select credential_id from app.dpp_issuance_bindings where credential_id=%s",
                     (credential,))


async def evidence_bookings(conn, credential_ids):
    # The original proof and separately recorded warnings are independent facts.
    # Restrict the read to bookings that have one of those links to an issuance.
    return await many(conn, """
        with linked as (
          select f.credential_id,e.booking_id from app.dpp_issuance_branch_evidence f
          join app.dpp_qualified_practice_evidence e on e.id=f.evidence_id
          where f.credential_id=any(%s::uuid[])
          union
          select w.credential_id,w.booking_id from app.dpp_practice_warnings w
          where w.credential_id=any(%s::uuid[])
        )
        select l.credential_id,b.id,b.family_id,b.provider_subject_id,b.recipient_subject_id,
          provider.deletion_state::text='active' as provider_active,
          recipient.deletion_state::text='active' as recipient_active,
          b.starts_at,b.ends_at,
          (b.recipient_subject_id=p.examiner_subject_id and exists (
            select 1 from app.dpp_recipient_admissions a
            join app.dpp_recipient_qualifications q on q.admission_id=a.id
            where a.booking_id=b.id and a.recipient_subject_id=b.recipient_subject_id
              and a.checkpoint in ('accept','response') and q.branch='teacher'
              and q.teacher_subject_id=b.recipient_subject_id and q.role_observed='teacher'
          )) as own_teacher
        from linked l join app.dpp_practice_bookings b on b.id=l.booking_id
        join app.dpp_issuance_bindings i on i.credential_id=l.credential_id and i.round_id=b.round_id
        join app.dpp_pass_bindings p on p.id=i.pass_binding_id and p.pin_id=b.pin_id
        join app.auth_subjects provider on provider.user_id=b.provider_subject_id
        join app.auth_subjects recipient on recipient.user_id=b.recipient_subject_id
        order by l.credential_id,b.starts_at,b.id
    """, (credential_ids, credential_ids))


async def correction_refs(conn, credential_ids):
    return await many(conn, """
        select credential_id,correction_event_id from app.dpp_practice_warnings
        where credential_id=any(%s::uuid[]) order by credential_id,recorded_at,id
    """, (credential_ids,))


async def current_directions(conn, bookings):
    if not bookings:
        return set()
    requested = {(b["family_id"], b["provider_subject_id"], b["recipient_subject_id"]) for b in bookings}
    pairs = requested | {(family, recipient, provider) for family, provider, recipient in requested}
    families, providers, recipients = zip(*pairs)
    pins = await many(conn, """
        select distinct b.family_id,b.provider_subject_id,b.round_id,b.pin_id
        from unnest(%s::uuid[],%s::uuid[],%s::uuid[]) pair(family,provider,recipient)
        join app.dpp_practice_bookings b on (b.family_id,b.provider_subject_id,b.recipient_subject_id)
                                         =(pair.family,pair.provider,pair.recipient)
        join app.dpp_subject_round_heads h on h.subject_id=b.provider_subject_id
            and h.family_id=b.family_id and h.round_id=b.round_id
        join app.dpp_qualified_practice_evidence e on e.booking_id=b.id and e.pin_id=b.pin_id
    """, (list(families), list(providers), list(recipients)))
    directions = set()
    for pin in pins:
        live = await requirements.qualified_evidence_rows(
            conn, round_id=pin["round_id"], pin_id=pin["pin_id"]
        )
        directions.update((pin["family_id"], pin["provider_subject_id"], e["recipient_subject_id"]) for e in live)
    return directions & pairs
