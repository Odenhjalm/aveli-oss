
from psycopg.rows import dict_row

STORED_STATUSES = ("not_chosen", "applied", "reviewed", "active", "rejected", "suspended")


async def one(conn, sql, params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchone()


async def many(conn, sql, params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchall()


async def lock(conn, subjects):
    await conn.execute(
        "select app.dpp_lock_subjects(%s::uuid[])", (sorted(set(map(str, subjects))),)
    )


async def now(conn):
    return (await one(conn, "select clock_timestamp() as instant"))["instant"]


async def subject(conn, user_id):
    return await one(
        conn,
        "select user_id, role::text as role, deletion_state::text as deletion_state from app.auth_subjects where user_id=%s",
        (user_id,),
    )


# --- command journal (C4-A10) -------------------------------------------------

async def command(conn, actor, command_id):
    return await one(
        conn, "select * from app.pro_commands where actor_id=%s and id=%s", (actor, command_id)
    )


async def record_command(conn, command_id, actor, operation, request_hmac, key_id, result_ref):
    await conn.execute(
        "insert into app.pro_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) values(%s,%s,%s,%s,%s,%s)",
        (command_id, actor, operation, request_hmac, key_id, result_ref),
    )


# --- eligibility and credentials ------------------------------------------------

async def passed_attempts(conn, user_id):
    return await many(
        conn,
        """select a.id, a.submitted_at, x.course_family_id
             from app.assessment_attempts a
             join app.assessment_versions v on v.id=a.version_id
             join app.assessments x on x.id=v.assessment_id
            where a.user_id=%s and a.passed and a.submitted_at is not null and x.scope::text='family'
            order by a.submitted_at, a.id""",
        (user_id,),
    )


async def own_attempt(conn, user_id, attempt_id):
    return await one(conn, "select id, passed, submitted_at from app.assessment_attempts where id=%s and user_id=%s", (attempt_id, user_id))


async def family_exists(conn, family_id):
    return await one(conn, "select id from app.course_families where id=%s", (family_id,)) is not None


async def active_credentials(conn, user_id):
    return await many(
        conn,
        """select c.id, c.course_family_id, c.issued_at, c.assessment_attempt_id, f.name as family_title
             from app.credentials c join app.course_families f on f.id=c.course_family_id
            where c.user_id=%s and c.status='active'::app.credential_status
            order by c.issued_at, c.id""",
        (user_id,),
    )


async def credential(conn, credential_id):
    return await one(
        conn,
        "select id, user_id, course_family_id, status::text as status, issued_at from app.credentials where id=%s",
        (credential_id,),
    )


async def latest_family_credential(conn, user_id, family_id):
    return await one(
        conn,
        """select id, status::text as status, issued_at from app.credentials
            where user_id=%s and course_family_id=%s order by issued_at desc, id desc limit 1""",
        (user_id, family_id),
    )


# --- status chain (C4-A06) ------------------------------------------------------

async def status_end(conn, user_id):
    return await one(
        conn,
        """select e.* from app.pro_status_events e
            where e.user_id=%s and not exists(select from app.pro_status_events s where s.previous_event_id=e.id)""",
        (user_id,),
    )


async def stored_status(conn, user_id):
    end = await status_end(conn, user_id)
    return end["to_status"] if end else "not_chosen"


async def status_events(conn, user_id):
    return await many(
        conn, "select * from app.pro_status_events where user_id=%s order by occurred_at, id", (user_id,)
    )


async def insert_status_event(conn, user_id, to_status, cause_kind, *, credential_event_id=None,
                              choice_event_id=None, application_id=None, review_decision_id=None,
                              other_source_ref=None, reason_code=None):
    end = await status_end(conn, user_id)
    return await one(
        conn,
        """insert into app.pro_status_events(user_id,previous_event_id,from_status,to_status,cause_kind,
             credential_event_id,choice_event_id,application_id,review_decision_id,other_source_ref,reason_code)
           values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (user_id, end["id"] if end else None, end["to_status"] if end else "not_chosen", to_status,
         cause_kind, credential_event_id, choice_event_id, application_id, review_decision_id,
         other_source_ref, reason_code),
    )


async def account_revision(conn, user_id):
    row = await one(
        conn,
        """select (select count(*) from app.pro_status_events where user_id=%s)
                + (select count(*) from app.pro_review_decisions where user_id=%s) + 1 as revision""",
        (user_id, user_id),
    )
    return int(row["revision"])


# --- presentations and answers (C4-A01, C4-A02) -----------------------------------

async def automatic_presentation(conn, user_id):
    return await one(
        conn, "select * from app.pro_presentations where user_id=%s and automatic", (user_id,)
    )


async def presentation(conn, user_id, presentation_id):
    return await one(
        conn, "select * from app.pro_presentations where user_id=%s and id=%s", (user_id, presentation_id)
    )


async def insert_presentation(conn, user_id, attempt_id, *, automatic, context, command_id, activation_id=None,
                              presentation_id=None):
    return await one(
        conn,
        """insert into app.pro_presentations(id,user_id,attempt_id,activation_id,automatic,context,command_id)
           values(coalesce(%s,gen_random_uuid()),%s,%s,%s,%s,%s,%s) returning *""",
        (presentation_id, user_id, attempt_id, activation_id, automatic, context, command_id),
    )


async def latest_choice(conn, user_id):
    return await one(
        conn,
        "select * from app.pro_choice_events where user_id=%s order by occurred_at desc, id desc limit 1",
        (user_id,),
    )


async def choice(conn, user_id, choice_id):
    return await one(
        conn, "select * from app.pro_choice_events where user_id=%s and id=%s", (user_id, choice_id)
    )


async def insert_choice(conn, user_id, *, choice, source, presentation_id, command_id):
    return await one(
        conn,
        """insert into app.pro_choice_events(user_id,choice,source,presentation_id,command_id)
           values(%s,%s,%s,%s,%s) returning *""",
        (user_id, choice, source, presentation_id, command_id),
    )


# --- applications (C4-A03, C4-A04) ------------------------------------------------

async def applications(conn, user_id):
    return await many(
        conn, "select * from app.pro_applications where user_id=%s order by opened_at, id", (user_id,)
    )


async def application(conn, application_id, *, user_id=None, for_update=False):
    sql = "select * from app.pro_applications where id=%s" + (" and user_id=%s" if user_id else "")
    params = (application_id, user_id) if user_id else (application_id,)
    return await one(conn, sql + (" for update" if for_update else ""), params)


async def latest_application(conn, user_id):
    return await one(
        conn,
        "select * from app.pro_applications where user_id=%s order by opened_at desc, id desc limit 1",
        (user_id,),
    )


async def application_in_state(conn, user_id, state):
    return await one(
        conn, "select * from app.pro_applications where user_id=%s and state=%s", (user_id, state)
    )


async def insert_application(conn, user_id, yes_event_id, *, previous_rejected_id=None):
    return await one(
        conn,
        """insert into app.pro_applications(user_id,yes_event_id,state,previous_rejected_id)
           values(%s,%s,'started',%s) returning *""",
        (user_id, yes_event_id, previous_rejected_id),
    )


async def set_application_state(conn, application_id, state, *, submitted_at=None, withdrawn_at=None):
    return await one(
        conn,
        """update app.pro_applications set state=%s, revision=revision+1,
             submitted_at=coalesce(%s,submitted_at), withdrawn_at=coalesce(%s,withdrawn_at)
            where id=%s returning *""",
        (state, submitted_at, withdrawn_at, application_id),
    )


async def current_terms(conn):
    return await one(
        conn, "select * from app.pro_terms_versions order by approved_at desc, id desc limit 1"
    )


async def insert_terms_acceptance(conn, application_id, user_id, terms_id, document_sha256, command_id):
    return await one(
        conn,
        """insert into app.pro_terms_acceptances(application_id,user_id,terms_id,document_sha256,command_id)
           values(%s,%s,%s,%s,%s) returning *""",
        (application_id, user_id, terms_id, document_sha256, command_id),
    )


async def terms_acceptance(conn, application_id, terms_id):
    """The application's acceptance of one terms version, or None; the substrate holds at most one."""
    return await one(
        conn,
        "select * from app.pro_terms_acceptances where application_id=%s and terms_id=%s",
        (application_id, terms_id),
    )


async def terms_acceptance_by_command(conn, user_id, command_id):
    return await one(
        conn,
        "select * from app.pro_terms_acceptances where user_id=%s and command_id=%s",
        (user_id, command_id),
    )


# --- reviewer authority (C4-A08) ---------------------------------------------------

async def authority_chain(conn, recipient_id):
    return await many(
        conn,
        "select * from app.pro_review_authority_events where recipient_id=%s order by recorded_at, id",
        (recipient_id,),
    )


async def authority_end(conn, recipient_id):
    return await one(
        conn,
        """select e.* from app.pro_review_authority_events e
            where e.recipient_id=%s and not exists(select from app.pro_review_authority_events n where n.previous_event_id=e.id)""",
        (recipient_id,),
    )


async def statement_consumed(conn, statement_id):
    return await one(
        conn, "select id from app.pro_review_authority_events where statement_id=%s", (statement_id,)
    )


async def insert_authority_event(conn, **f):
    return await one(
        conn,
        """insert into app.pro_review_authority_events(recipient_id,action,previous_event_id,decision_owner,
             statement_id,decision_document_ref,decision_document_bytes,document_sha256,statement_sha256,
             source_commit,signed_expected_previous,registration_proof_ref,registered_by)
           values(%(recipient_id)s,%(action)s,%(previous_event_id)s,'person:owner',%(statement_id)s,
                  %(decision_document_ref)s,%(decision_document_bytes)s,%(document_sha256)s,%(statement_sha256)s,
                  %(source_commit)s,%(signed_expected_previous)s,%(registration_proof_ref)s,%(registered_by)s)
           returning *""",
        f,
    )


# --- review decisions and admissions (C4-A05) -----------------------------------------

async def decisions(conn, user_id):
    return await many(
        conn,
        "select * from app.pro_review_decisions where user_id=%s order by decided_at, id",
        (user_id,),
    )


async def decision(conn, decision_id):
    return await one(conn, "select * from app.pro_review_decisions where id=%s", (decision_id,))


async def insert_decision(conn, *, decision_id, user_id, application_id, reviewer_id, authority_event_id, outcome,
                          reason_code, expected_revision, command_id, conflict_checked_at,
                          review_basis="special_grant", basis_credential_id=None):
    return await one(
        conn,
        """insert into app.pro_review_decisions(id,user_id,application_id,reviewer_id,authority_event_id,outcome,
             reason_code,expected_revision,command_id,conflict_clear,conflict_checked_at,review_basis,basis_credential_id)
           values(%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s) returning *""",
        (decision_id, user_id, application_id, reviewer_id, authority_event_id, outcome, reason_code,
         expected_revision, command_id, conflict_checked_at, review_basis, basis_credential_id),
    )


async def insert_conflict_sources(conn, decision_id, subject_id):
    """C4-A05: the subject's teacher relations the circle check read, as minimized refs."""
    rows = await teacher_relations(conn, subject_id)
    for r in rows:
        await conn.execute(
            "insert into app.pro_review_conflict_sources(decision_id,source_kind,source_ref,teacher_id) values(%s,%s,%s,%s) on conflict do nothing",
            (decision_id, r["source_kind"], r["source_ref"], r["teacher_id"]))
    return len(rows)


async def teacher_relations(conn, subject_id):
    return await many(
        conn,
        """select 'enrollment' as source_kind, e.id as source_ref, c.teacher_id
             from app.course_enrollments e join app.courses c on c.id=e.course_id
            where e.user_id=%(s)s and e.enrollment_origin::text<>'reach_only'
           union
           select 'passed_attempt', a.id, f.teacher_id
             from app.assessment_attempts a join app.assessment_versions v on v.id=a.version_id
             join app.assessments x on x.id=v.assessment_id join app.course_families f on f.id=x.course_family_id
            where a.user_id=%(s)s and x.scope::text='family'
           union
           select 'historical_course_teacher', a.id, (s.snapshot->>'teacher_id')::uuid
             from app.assessment_attempts a join app.assessment_review_submissions s on s.original_version_id=a.version_id
             join app.assessment_versions v on v.id=a.version_id join app.assessments x on x.id=v.assessment_id
            where a.user_id=%(s)s and x.scope::text='family' and (s.snapshot->>'teacher_id') ~ '^[0-9a-f-]{36}$'
           union
           select 'credential', c.id, f.teacher_id
             from app.credentials c join app.course_families f on f.id=c.course_family_id where c.user_id=%(s)s
           union
           select 'historical_course_teacher', b.id, b.examiner_subject_id
             from app.dpp_pass_bindings b join app.dpp_requirement_pins p on p.id=b.pin_id where p.subject_id=%(s)s""",
        {"s": subject_id},
    )


async def insert_admission(conn, *, reviewer_id, subject_id, authority_event_id, projection_kind, application_id=None,
                           review_basis="special_grant", basis_credential_id=None):
    return await one(
        conn,
        """insert into app.pro_review_admissions(reviewer_id,subject_id,authority_event_id,application_id,projection_kind,
             review_basis,basis_credential_id)
           values(%s,%s,%s,%s,%s,%s,%s) returning id""",
        (reviewer_id, subject_id, authority_event_id, application_id, projection_kind, review_basis, basis_credential_id),
    )


async def review_basis(conn, reviewer_id, subject_id, authority_event_id=None, application_id=None):
    basis = ("app.dpp_pro_application_review_basis(%(r)s,%(p)s,%(a)s)" if application_id is not None
             else "app.dpp_pro_review_basis(%(r)s,%(s)s,%(a)s)")
    row = await one(
        conn,
        """select b.basis, case when b.basis='credential_holder'
                               then app.dpp_pro_shared_family_credential(%(r)s,%(s)s) end as credential_id
             from (select """ + basis + """ as basis) b""",
        {"r": reviewer_id, "s": subject_id, "a": authority_event_id, "p": application_id},
    )
    return row if row and row["basis"] else None


async def application_review_order(conn, application_id):
    """The review order of the terms version the application last accepted, or None (slot 0202)."""
    row = await one(
        conn,
        """select app.dpp_pro_terms_review_order(t.document_sha256) as review_order
             from app.pro_terms_acceptances t where t.application_id=%s
            order by t.accepted_at desc, t.id desc limit 1""",
        (application_id,),
    )
    return row["review_order"] if row else None


async def may_review_without_grant(conn, reviewer_id):
    """A course teacher or a holder of a valid diploma can have applicants to review."""
    row = await one(
        conn,
        """select exists(select from app.auth_subjects where user_id=%(r)s and role::text='teacher')
               or exists(select from app.credentials where user_id=%(r)s and status='active'::app.credential_status) as ok""",
        {"r": reviewer_id},
    )
    return bool(row["ok"])


async def pending_submissions(conn, *, after=None, limit=50):
    return await many(
        conn,
        """select a.id, a.user_id, a.submitted_at
             from app.pro_applications a
            where a.state='submitted'
              and coalesce((select e.to_status from app.pro_status_events e where e.user_id=a.user_id
                             and not exists(select from app.pro_status_events s where s.previous_event_id=e.id)),'not_chosen')='applied'
              and (%s::timestamptz is null or (a.submitted_at, a.id) > (%s::timestamptz, %s::uuid))
            order by a.submitted_at, a.id limit %s""",
        (after[0] if after else None, after[0] if after else None, after[1] if after else None, limit),
    )


async def accounts_with_status(conn, stored_statuses):
    """Subjects whose current stored status is one of the given, plus their status."""
    return await many(
        conn,
        """select e.user_id, e.to_status as status from app.pro_status_events e
            where not exists(select from app.pro_status_events s where s.previous_event_id=e.id)
              and e.to_status = any(%s::text[])""",
        (list(stored_statuses),),
    )


# --- family rights (C4-A07) --------------------------------------------------------------

async def rights(conn, user_id):
    return await many(
        conn,
        """select r.*, f.name as family_title, c.status::text as credential_status
             from app.pro_family_rights r
             join app.course_families f on f.id=r.course_family_id
             join app.credentials c on c.id=r.credential_id
            where r.user_id=%s order by r.saved_at, r.id""",
        (user_id,),
    )


async def live_right(conn, user_id, family_id):
    return await one(
        conn,
        "select * from app.pro_family_rights where user_id=%s and course_family_id=%s and ended_at is null",
        (user_id, family_id),
    )


async def right_for_credential(conn, credential_id):
    return await one(conn, "select * from app.pro_family_rights where credential_id=%s", (credential_id,))


async def insert_right(conn, user_id, family_id, credential_id, status_event_id):
    return await one(
        conn,
        """insert into app.pro_family_rights(user_id,course_family_id,credential_id,status_event_id)
           values(%s,%s,%s,%s) returning *""",
        (user_id, family_id, credential_id, status_event_id),
    )


async def end_right(conn, right_id, reason):
    return await one(
        conn,
        "update app.pro_family_rights set ended_at=clock_timestamp(), end_reason=%s where id=%s and ended_at is null returning *",
        (reason, right_id),
    )


# --- consumer positions and activation attempts (C4-A09, C4-A12) ---------------------------

async def unprocessed_credential_events(conn, *, limit=100):
    return await many(
        conn,
        """select e.id as event_id, e.event::text as event, e.credential_id, e.created_at, c.user_id, c.course_family_id
             from app.credential_events e join app.credentials c on c.id=e.credential_id
            where e.event::text in ('issued','revoked')
              and not exists(select from app.pro_consumer_positions p where p.event_id=e.id)
            order by e.created_at, e.id limit %s""",
        (limit,),
    )


async def credential_event(conn, event_id):
    return await one(
        conn,
        """select e.id as event_id, e.event::text as event, e.credential_id, e.created_at, c.user_id, c.course_family_id
             from app.credential_events e join app.credentials c on c.id=e.credential_id where e.id=%s""",
        (event_id,),
    )


async def position(conn, event_id):
    return await one(conn, "select * from app.pro_consumer_positions where event_id=%s", (event_id,))


async def insert_position(conn, source, credential_id, event_id):
    await conn.execute(
        "insert into app.pro_consumer_positions(source,credential_id,event_id) values(%s,%s,%s) on conflict do nothing",
        (source, credential_id, event_id),
    )


async def attempt_count(conn, event_id):
    row = await one(
        conn, "select count(*) as n from app.pro_activation_attempts_log where credential_event_id=%s", (event_id,)
    )
    return int(row["n"])


async def insert_attempt(conn, *, user_id, credential_id, event_id, attempt_no, status_class, escalation_ref=None):
    await conn.execute(
        """insert into app.pro_activation_attempts_log(user_id,credential_id,credential_event_id,attempt_no,status_class,escalation_ref)
           values(%s,%s,%s,%s,%s,%s)""",
        (user_id, credential_id, event_id, attempt_no, status_class, escalation_ref),
    )


async def latest_activation_attempt(conn, user_id):
    return await one(
        conn,
        """select l.* from app.pro_activation_attempts_log l
            where l.user_id=%s order by l.occurred_at desc, l.attempt_no desc limit 1""",
        (user_id,),
    )


async def reviewed_candidates(conn, *, limit=100):
    return await many(
        conn,
        """select e.user_id, e.id as status_event_id, e.occurred_at
             from app.pro_status_events e
            where e.to_status='reviewed'
              and not exists(select from app.pro_status_events s where s.previous_event_id=e.id)
              and exists(select from app.credentials c where c.user_id=e.user_id and c.status='active'::app.credential_status)
              and exists(select from app.auth_subjects a where a.user_id=e.user_id and a.deletion_state::text='active' and a.role::text<>'teacher')
            order by e.occurred_at, e.id limit %s""",
        (limit,),
    )


async def active_candidates_missing_rights(conn, *, limit=100):
    return await many(
        conn,
        """select distinct e.user_id, e.id as status_event_id
             from app.pro_status_events e
             join app.credentials c on c.user_id=e.user_id and c.status='active'::app.credential_status
             join app.auth_subjects a on a.user_id=e.user_id and a.deletion_state::text='active' and a.role::text<>'teacher'
            where e.to_status='active'
              and not exists(select from app.pro_status_events s where s.previous_event_id=e.id)
              and not exists(select from app.pro_family_rights r where r.user_id=e.user_id and r.course_family_id=c.course_family_id and r.ended_at is null)
            limit %s""",
        (limit,),
    )


async def role_end_event_after(conn, user_id, since):
    return await one(
        conn,
        """select event_id as id, created_at from app.auth_events
            where subject_user_id=%s and event_type='teacher_role_revoked' and created_at>=%s
            order by created_at desc limit 1""",
        (user_id, since),
    )


async def reactivation_event_after(conn, user_id, since):
    return await one(
        conn,
        """select id, created_at from app.account_deletion_events
            where subject_user_id=%s and event_type::text='operator_recovery_completed' and created_at>=%s
            order by created_at desc limit 1""",
        (user_id, since),
    )



async def latest_seller_binding(conn, user_id, *, mode):
    return await one(conn,
        "select * from app.connect_account_bindings where user_id=%s and mode=%s "
        "and origin in ('ja_fact','teacher_request') order by bound_at desc,id desc limit 1",
        (user_id,mode))


async def latest_ja_fact_binding(conn, user_id):
    return await one(
        conn,
        """select * from app.connect_account_bindings where user_id=%s and origin='ja_fact'
            order by bound_at desc, id desc limit 1""",
        (user_id,),
    )


async def current_readiness(conn, binding_id):
    return await one(
        conn,
        """select o.readiness_class, o.observed_at from app.connect_readiness_current c
             join app.connect_readiness_observations o on o.id=c.observation_id where c.binding_id=%s""",
        (binding_id,),
    )


async def latest_tax_status(conn, binding_id):
    return await one(
        conn,
        """select status, observed_at from app.connect_tax_observations where binding_id=%s
            order by observed_at desc, id desc limit 1""",
        (binding_id,),
    )


async def membership(conn, user_id):
    from . import memberships

    return await memberships.get_membership(str(user_id), conn=conn)


async def family_title(conn, family_id):
    row = await one(conn, "select name from app.course_families where id=%s", (family_id,))
    return row["name"] if row else None
