
from .practice_reports import one, many


async def reports(conn, *, limit=100, after=None):
    # Due-only discovery: a report is work only while private bodies remain
    # past a stop, a suppression needs review, or a dependency review is due.
    # Everything else is never locked or rewritten by a sweep.
    return await many(
        conn,
        """select r.id from app.dpp_practice_reports r
        where (%s::uuid is null or r.id>%s) and (
          exists(select 1 from app.dpp_report_revisions v
            join app.dpp_report_revision_bodies b on b.revision_id=v.id
            where v.report_id=r.id and (app.dpp_report_whole_stop(r.id)<=clock_timestamp()
              or exists(select 1 from app.dpp_report_erasure_orders e
                where e.report_id=r.id and e.effective_at<=clock_timestamp())))
          or exists(select 1 from app.dpp_report_restore_suppressions s
            where s.report_id=r.id and s.expires_at<=clock_timestamp()
              and ((s.backup_horizon_verified_at is not null and not s.pending_restore)
                or s.next_review_at is null or s.next_review_at<=clock_timestamp()))
          or exists(select 1 from app.dpp_report_skeleton_dependencies d
            where d.report_id=r.id and d.review_due_at<=clock_timestamp())
          or (app.dpp_report_whole_stop(r.id)<=clock_timestamp() and not exists(
            select 1 from app.dpp_body_purge_events e where e.category='A12' and e.target_ref=r.id)))
        order by r.id limit %s""",
        (after, after, limit),
    )


async def pending_review(conn, report_id):
    row = await one(
        conn,
        """select exists(select 1 from app.dpp_report_restore_suppressions s
            where s.report_id=%s and s.expires_at<=clock_timestamp()
              and ((s.backup_horizon_verified_at is not null and not s.pending_restore)
                or s.next_review_at is null or s.next_review_at<=clock_timestamp()))
          or exists(select 1 from app.dpp_report_skeleton_dependencies d
            where d.report_id=%s and d.review_due_at<=clock_timestamp()) as due""",
        (report_id, report_id),
    )
    return bool(row and row["due"])


async def report_policy(conn, report_id):
    return await one(
        conn,
        """select r.*,t.definition_ref,p.category,p.retention_months,p.anchor_code,
        p.authority_sha256,app.dpp_hi_template_ref(t.definition_ref) as exact_hi,
        app.dpp_report_whole_stop(r.id) as whole_stop,
        app.dpp_add_utc_months(r.first_saved_at,p.retention_months) as policy_expiry
        from app.dpp_practice_reports r join app.dpp_reflection_templates t on t.id=r.template_id
        join app.dpp_data_policies p on p.policy_ref=r.policy_ref where r.id=%s""",
        (report_id,),
    )


async def due_scopes(conn, report_id):
    # Even an empty first revision has a terminal scope and gets a truthful
    # already_absent receipt. Existing fields/variants are never returned.
    return await many(
        conn,
        """select 'whole' as kind,null::uuid as revision_id,null::text as field_id,
          app.dpp_report_whole_stop(%s) as cutoff
          where app.dpp_report_whole_stop(%s)<=clock_timestamp()
        union all select 'erasure',e.revision_id,e.field_id,e.effective_at
          from app.dpp_report_erasure_orders e where e.report_id=%s
          and e.effective_at<=clock_timestamp()
        order by kind,revision_id nulls first,field_id nulls first,cutoff""",
        (report_id, report_id, report_id),
    )


async def purge_bodies(conn, report_id):
    fields = await conn.execute(
        """delete from app.dpp_report_field_bodies f using app.dpp_report_revisions v
        where v.id=f.revision_id and v.report_id=%s
        and app.dpp_report_field_stop(v.report_id,v.id,f.field_id)<=clock_timestamp()""",
        (report_id,),
    )
    variants = await conn.execute(
        """delete from app.dpp_report_revision_bodies b using app.dpp_report_revisions v
        where v.id=b.revision_id and v.report_id=%s and
        (app.dpp_report_whole_stop(v.report_id)<=clock_timestamp() or exists(
        select 1 from app.dpp_report_erasure_orders e where e.report_id=v.report_id
        and e.revision_id=v.id and e.field_id is null and e.effective_at<=clock_timestamp()))""",
        (report_id,),
    )
    return fields.rowcount + variants.rowcount


async def notes(conn, *, limit=100, after=None):
    # Due-only discovery with the same deadline as note_policy; a note without
    # a bound clock and without an account cutoff is never selected.
    return await many(
        conn,
        """select n.id from app.dpp_response_note_revisions n
        join app.dpp_response_note_bodies b on b.revision_id=n.id
        join app.dpp_data_policies p on p.policy_ref=n.policy_ref
        where (%s::uuid is null or n.id>%s)
          and least(app.dpp_add_utc_months((select min(f.saved_at) from app.dpp_response_note_revisions f
              where f.response_event_id=n.response_event_id),p.retention_months),
            (select c.cutoff_at from app.dpp_report_account_cutoffs c where c.subject_id=n.author_subject_id))
            <=clock_timestamp()
        order by n.id limit %s""",
        (after, after, limit),
    )


async def note_policy(conn, revision_id):
    return await one(
        conn,
        """select n.id,n.response_event_id,n.author_subject_id,n.policy_ref,e.booking_id,
        p.category,p.anchor_code,p.retention_months,p.authority_sha256,
        least(app.dpp_add_utc_months((select min(first.saved_at) from app.dpp_response_note_revisions first
          where first.response_event_id=n.response_event_id),p.retention_months),
          (select cutoff_at from app.dpp_report_account_cutoffs where subject_id=n.author_subject_id)) as deadline,
        (select min(e.occurred_at) from app.dpp_body_purge_events e where e.category='A13'
          and e.target_ref=n.response_event_id and e.policy_ref=n.policy_ref
          and (e.revision_ref is null or e.revision_ref=n.id)) as accepted_purge_at
        from app.dpp_response_note_revisions n join app.dpp_response_events e on e.id=n.response_event_id
        join app.dpp_data_policies p on p.policy_ref=n.policy_ref where n.id=%s""",
        (revision_id,),
    )


async def refresh_dependencies(conn, report_id):
    await conn.execute(
        """with t(ts) as (select clock_timestamp()), live(kind,ref,owner) as (
          select 'booking',booking_id,'C3 booking: prevents first-save reset while booking is replayable'
          from app.dpp_practice_reports where id=%s
          union select 'idempotency',c.command_id,'C3 command owner: exact immutable revision replay'
          from app.dpp_commands c join app.dpp_report_revisions v
            on c.result_ref=v.id or c.bound_revision_ref=v.id where v.report_id=%s
          union select 'idempotency',v.command_id,'C3 reflection: first-write and revision command identity'
            from app.dpp_report_revisions v where v.report_id=%s
          union select 'restore',id,'M11: current suppression and isolated replay dependency'
            from app.dpp_report_restore_suppressions where report_id=%s
          union select 'case',case_id,'A24 owner: exact original target evidence'
            from app.dpp_report_case_targets where report_id=%s
          union select 'read_audit',id,'A26 owner: unexpired exact read receipt'
            from app.dpp_report_read_receipts cross join t where report_id=%s and expires_at>t.ts
        ), released as (
          update app.dpp_report_skeleton_dependencies d set
            released_at=coalesce(released_at,t.ts),checked_at=t.ts,
            review_due_at=t.ts+interval '30 days'
          from t where report_id=%s and not exists(select 1 from live l where l.kind=d.dependency_kind and l.ref=d.dependency_ref)
        ) insert into app.dpp_report_skeleton_dependencies
          (report_id,dependency_kind,dependency_ref,owner_ref,checked_at,review_due_at)
          select %s,kind,ref,min(owner),min(t.ts),min(t.ts)+interval '30 days'
          from live cross join t group by kind,ref on conflict(report_id,dependency_kind,dependency_ref)
          do update set owner_ref=excluded.owner_ref,checked_at=excluded.checked_at,
            review_due_at=excluded.review_due_at,released_at=null""",
        (report_id,) * 8,
    )
    # Released registry rows are not another indefinite evidence store.
    await conn.execute(
        "delete from app.dpp_report_skeleton_dependencies where report_id=%s and released_at is not null",
        (report_id,),
    )


async def clean_suppressions(conn, report_id):
    removed = await conn.execute(
        """delete from app.dpp_report_restore_suppressions where report_id=%s
        and expires_at<=clock_timestamp() and backup_horizon_verified_at is not null
        and backup_horizon_verified_at>=purged_at+interval '35 days'
        and backup_horizon_verified_at<=clock_timestamp() and not pending_restore""",
        (report_id,),
    )
    blocked = await conn.execute(
        """update app.dpp_report_restore_suppressions set
        incident_ref=coalesce(incident_ref,'m11:suppression-dependency:'||id::text),
        next_review_at=clock_timestamp()+interval '1 day'
        where report_id=%s and expires_at<=clock_timestamp()
        and (next_review_at is null or next_review_at<=clock_timestamp())""",
        (report_id,),
    )
    return removed.rowcount, blocked.rowcount


async def close_terminal_cases(conn):
    # Native prune revalidates exact targets and all A25/A26 deadlines under W01
    # locks. case_end already closes access at the deadline before this sweep.
    return (await one(conn, "select app.dpp_prune_report_access_evidence() as n"))["n"]


async def overdue_bodies(conn):
    """Measure remaining overdue bodies independently of successful purge receipts.

    Counts are per A12 report and per A13 revision. No body, variant, field id,
    subject or booking id leaves this aggregate query.
    """
    return await one(
        conn,
        """with report_stops as (
          select v.report_id,
            app.dpp_report_field_stop(v.report_id,v.id,f.field_id) as cutoff
          from app.dpp_report_field_bodies f
          join app.dpp_report_revisions v on v.id=f.revision_id
          union all
          select v.report_id,least(app.dpp_report_whole_stop(v.report_id),
            (select min(e.effective_at) from app.dpp_report_erasure_orders e
             where e.report_id=v.report_id and e.revision_id=v.id and e.field_id is null))
          from app.dpp_report_revision_bodies b
          join app.dpp_report_revisions v on v.id=b.revision_id
        ), note_stops as (
          select n.id,least(
            app.dpp_add_utc_months((select min(f.saved_at)
              from app.dpp_response_note_revisions f
              where f.response_event_id=n.response_event_id),p.retention_months),
            (select c.cutoff_at from app.dpp_report_account_cutoffs c
              where c.subject_id=n.author_subject_id),
            (select min(e.occurred_at) from app.dpp_body_purge_events e
              where e.category='A13' and e.target_ref=n.response_event_id
                and e.policy_ref=n.policy_ref
                and (e.revision_ref is null or e.revision_ref=n.id))) as cutoff
          from app.dpp_response_note_revisions n
          join app.dpp_response_note_bodies b on b.revision_id=n.id
          join app.dpp_data_policies p on p.policy_ref=n.policy_ref
        ), overdue as (
          select 'A12' as category,min(cutoff) as cutoff from report_stops
          where cutoff<statement_timestamp()-interval '24 hours' group by report_id
          union all
          select 'A13',cutoff from note_stops
          where cutoff<statement_timestamp()-interval '24 hours'
        )
        select count(*) as overdue_open,
          count(*) filter(where category='A12') as overdue_reports,
          count(*) filter(where category='A13') as overdue_notes,
          coalesce(max(extract(epoch from statement_timestamp()-cutoff))::bigint,0)
            as oldest_overdue_seconds
        from overdue""",
    )


async def pending_practice_terms_receipts(conn):
    return await one(
        conn,
        """select count(*) as pending_count
        from app.dpp_commands c
        join app.auth_subjects s on s.user_id=c.actor_subject_id
        left join app.dpp_practice_terms_erasures e on e.receipt_owner_user_id=c.actor_subject_id
        where c.domain='practice' and c.operation='booking_accept'
          and (s.deletion_state::text in ('tombstoned','anonymized')
               or e.receipt_owner_user_id is not null)""",
    )


async def practice_terms_erasure_journal(conn):
    """Include unreconciled closed accounts without exporting receipt evidence."""
    return await many(
        conn,
        """select e.receipt_owner_user_id,e.account_closed_at
        from app.dpp_practice_terms_erasures e
        union all
        select distinct s.user_id,coalesce(s.tombstoned_at,s.anonymized_at)
        from app.auth_subjects s join app.dpp_commands c on c.actor_subject_id=s.user_id
        where s.deletion_state::text in ('tombstoned','anonymized')
          and c.domain='practice' and c.operation='booking_accept'
          and not exists(select 1 from app.dpp_practice_terms_erasures e
                         where e.receipt_owner_user_id=s.user_id)
        order by receipt_owner_user_id""",
    )
