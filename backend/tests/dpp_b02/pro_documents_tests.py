"""Typed Pro/Connect and diploma-document proofs; disposable PG, synthetic subjects only."""
from uuid import uuid4, UUID
from datetime import datetime, timezone, timedelta
import psycopg
import json
import time
from concurrent.futures import ThreadPoolExecutor
from core_tests import seed_core
from pro_conflict_tests import run as run_conflict_tests


def run(conn, connect=None):
    cases=[]
    def ok(label): cases.append({'id':label,'result':'PASS','status':'PASS'})
    def denied(label,sql,args=(),expected=None):
        try:
            with conn.transaction(): conn.execute(sql,args)
        except psycopg.Error as exc:
            if expected: assert expected in str(exc),(label,str(exc))
            ok(label)
        else: raise AssertionError(label+' unexpectedly allowed')
    with conn.transaction(force_rollback=True):
        d=seed_core(conn); user=d['user']; other=d['other']; admin=d['admin']; now=datetime.now(timezone.utc)
        def command(domain='pro',actor=user,operation='choice'):
            i=uuid4()
            conn.execute(f'insert into app.{domain}_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) values(%s,%s,%s,%s,%s,%s)',(i,actor,operation,b'x'*32,'synthetic-k1',uuid4()))
            return i
        presentation=uuid4()
        conn.execute("insert into app.pro_presentations(id,user_id,attempt_id,automatic,context,command_id) values(%s,%s,%s,true,'result',%s)",(presentation,user,d['attempt'],command(operation='presentation')))
        denied('C4.own_pass_required',"insert into app.pro_presentations(user_id,attempt_id,automatic,context,command_id) values(%s,%s,false,'result',%s)",(other,d['attempt'],command(actor=other,operation='presentation')),'pro_requires_own_pass')
        denied('C4.automatic_once',"insert into app.pro_presentations(user_id,attempt_id,automatic,context,command_id) values(%s,%s,true,'result',%s)",(user,d['attempt'],command(operation='presentation')))
        yes,no=uuid4(),uuid4()
        for i,v in [(yes,True),(no,False)]:
            conn.execute("insert into app.pro_choice_events(id,user_id,choice,source,presentation_id,command_id) values(%s,%s,%s,'result',%s,%s)",(i,user,v,presentation,command()))
        denied('C4.choice_append_only','update app.pro_choice_events set choice=false where id=%s',(yes,),'immutable')
        denied('C4.application_requires_yes',"insert into app.pro_applications(user_id,yes_event_id,state) values(%s,%s,'started')",(user,no),'pro_requires_yes_fact')
        application=uuid4()
        conn.execute("insert into app.pro_applications(id,user_id,yes_event_id,state,opened_at,submitted_at) values(%s,%s,%s,'submitted',%s,%s)",(application,user,yes,now,now))
        denied('C4.one_pending_application',"insert into app.pro_applications(user_id,yes_event_id,state) values(%s,%s,'started')",(user,yes))
        terms='synthetic-terms-'+str(uuid4())
        conn.execute("insert into app.pro_terms_versions values(%s,%s,'synthetic-p10a',%s)",(terms,'a'*64,now))
        denied('C4.terms_exact_hash',"insert into app.pro_terms_acceptances(application_id,user_id,terms_id,document_sha256,command_id) values(%s,%s,%s,%s,%s)",(application,user,terms,'b'*64,command(operation='submit')))
        conn.execute("insert into app.pro_terms_acceptances(application_id,user_id,terms_id,document_sha256,command_id) values(%s,%s,%s,%s,%s)",(application,user,terms,'a'*64,command(operation='submit')))
        def pro_grant(action='grant',previous=None):
            i=uuid4()
            conn.execute("insert into app.pro_review_authority_events(id,recipient_id,action,previous_event_id,decision_owner,statement_id,decision_document_ref,decision_document_bytes,document_sha256,statement_sha256,source_commit,signed_expected_previous,registration_proof_ref,registered_by) values(%s,%s,%s,%s,'person:owner',%s,'synthetic-proof',%s,%s,%s,%s,%s,%s,%s)",(i,admin,action,previous,uuid4(),b'synthetic-signed-document','c'*64,'d'*64,'e'*40,previous,uuid4(),admin))
            return i
        grant=pro_grant()
        def review(authority,revision=1):
            return (user,application,admin,authority,revision,command(actor=admin,operation='review'),now)
        review_sql="insert into app.pro_review_decisions(user_id,application_id,reviewer_id,authority_event_id,outcome,expected_revision,command_id,conflict_clear,conflict_checked_at) values(%s,%s,%s,%s,'approve',%s,%s,true,%s)"
        denied('C4.review_expected_revision',review_sql,review(grant,2),'revision_conflict')
        conn.execute(review_sql,review(grant));ok('C4.own_current_application_review')
        conn.execute("insert into app.pro_review_admissions(reviewer_id,subject_id,authority_event_id,application_id,projection_kind) values(%s,%s,%s,%s,'application_summary')",(admin,user,grant,application));ok('C4.read_admission_retained_without_body')
        revoked=pro_grant('revoke',grant)
        denied('C4.read_admission_old_grant_denied',"insert into app.pro_review_admissions(reviewer_id,subject_id,authority_event_id,application_id,projection_kind) values(%s,%s,%s,%s,'application_summary')",(admin,user,grant,application),'authority_required')
        denied('C4.revoked_grant_no_fallback',review_sql,review(grant),'not_authorized')
        denied('C4.authority_stale_predecessor',"insert into app.pro_review_authority_events(recipient_id,action,previous_event_id,decision_owner,statement_id,decision_document_ref,decision_document_bytes,document_sha256,statement_sha256,source_commit,signed_expected_previous,registration_proof_ref,registered_by) values(%s,'grant',%s,'person:owner',%s,'synthetic',%s,%s,%s,%s,%s,%s,%s)",(admin,grant,uuid4(),b'synthetic','c'*64,'d'*64,'e'*40,grant,uuid4(),admin),'stale_predecessor')
        denied('C4.status_cause_typed',"insert into app.pro_status_events(user_id,from_status,to_status,cause_kind,choice_event_id) values(%s,'not_chosen','applied','submission',%s)",(user,yes))
        conn.execute("insert into app.pro_status_events(user_id,from_status,to_status,cause_kind,application_id) values(%s,'not_chosen','applied','submission',%s)",(user,application));ok('C4.typed_status_source')
        # Typed Connect reservation, binding and monotonic observation. No provider calls.
        creation,binding=uuid4(),uuid4()
        creation_sql="insert into app.connect_creations(id,user_id,request_ref,metadata_ref,origin,yes_event_id,configuration_version,mode,state) values(%s,%s,%s,%s,'ja_fact',%s,'synthetic-v1','test','pending')"
        denied('C5A.creation_requires_yes',creation_sql,(uuid4(),user,uuid4(),uuid4(),no),'requires_yes_fact')
        conn.execute(creation_sql,(creation,user,uuid4(),uuid4(),yes))
        yes_at=conn.execute('select occurred_at from app.pro_choice_events where id=%s',(yes,)).fetchone()[0]
        bind_sql="insert into app.connect_account_bindings(id,user_id,provider_account_id,mode,configuration_version,origin,creation_id,yes_event_id,yes_occurred_at) values(%s,%s,%s,'test',%s,'ja_fact',%s,%s,%s)"
        denied('C5A.binding_exact_configuration',bind_sql,(binding,user,'acct_SYNTHETIC'+uuid4().hex,'wrong',creation,yes,yes_at),'binding_mismatch')
        conn.execute(bind_sql,(binding,user,'acct_SYNTHETIC'+uuid4().hex,'synthetic-v1',creation,yes,yes_at))
        cgrant=uuid4()
        conn.execute("insert into app.connect_authority_events(id,recipient_id,action,decision_owner,decision_ref,registered_by) values(%s,%s,'grant','person:owner','synthetic-connect-authority',%s)",(cgrant,admin,admin))
        conn.execute("insert into app.connect_operator_admissions(operator_id,binding_id,authority_event_id,projection_kind) values(%s,%s,%s,'binding_summary')",(admin,binding,cgrant));ok('C5A.distinct_connect_authority_read_admission')
        conn.execute("insert into app.connect_authority_events(recipient_id,action,previous_event_id,decision_owner,decision_ref,registered_by) values(%s,'revoke',%s,'person:owner','synthetic-connect-revoke',%s)",(admin,cgrant,admin))
        denied('C5A.revoked_read_admission_denied',"insert into app.connect_operator_admissions(operator_id,binding_id,authority_event_id,projection_kind) values(%s,%s,%s,'binding_summary')",(admin,binding,cgrant),'authority_required')
        old_obs,new_obs=uuid4(),uuid4()
        for obs,start in [(old_obs,now-timedelta(minutes=2)),(new_obs,now-timedelta(minutes=1))]:
            conn.execute("insert into app.connect_readiness_observations(id,binding_id,readiness_class,card_payments_status,transfers_status,requirements_due_count,requirements_class,has_disabled_reason,read_started_at,source) values(%s,%s,'pending','pending','pending',1,'currently_due',false,%s,'member_refresh')",(obs,binding,start))
        conn.execute('insert into app.connect_readiness_current values(%s,%s)',(binding,new_obs))
        denied('C5A.newest_started_read_wins','update app.connect_readiness_current set observation_id=%s where binding_id=%s',(old_obs,binding),'stale_observation')
        conn.execute('insert into app.connect_last_activity values(%s,%s)',(user,now))
        denied('C5A.activity_does_not_rewind','update app.connect_last_activity set last_activity_at=%s where user_id=%s',(now-timedelta(days=1),user),'must_advance')
        # No public or inherited service-role access to private substrates.
        tables=[r[0] for r in conn.execute("select tablename from pg_tables where schemaname='app' and (starts_with(tablename,'pro_') or starts_with(tablename,'connect_') or starts_with(tablename,'credential_document_'))").fetchall()]
        for t in tables:
            assert conn.execute("select relrowsecurity from pg_class where oid=%s::regclass",('app.'+t,)).fetchone()[0],t
            for role in ('anon','authenticated','service_role'):
                assert not conn.execute('select has_table_privilege(%s,%s,\'SELECT,INSERT,UPDATE,DELETE\')',(role,'app.'+t)).fetchone()[0],(role,t)
        for role in ('anon','authenticated','service_role'):
            assert not conn.execute("select has_function_privilege(%s,'app.dpp_document_confirm(uuid,uuid,uuid,text)','EXECUTE')",(role,)).fetchone()[0]
        ok('ACCESS.all_private_relations_deny_direct_browser_and_service_role')
        # Document template carries exact family/title/examiner and immutable package hashes.
        template=uuid4()
        conn.execute("insert into app.credential_document_templates(id,course_family_id,template_id,template_version,package_id,package_sha256,pdf_member,pdf_sha256,renderer_version,renderer_sha256,font_sha256,approved_title,examiner_signature_name,education_variant_ref,compatibility_approved,compatibility_evidence_ref) values(%s,%s,'synthetic','v1','synthetic-package',%s,'template.pdf',%s,'renderer-v1',%s,%s,'Synthetic Diploma','Synthetic Teacher','synthetic-education',true,'synthetic-compatibility')",(template,d['family'],'1'*64,'2'*64,'3'*64,'4'*64))
        confirm='select app.dpp_document_confirm(%s,%s,%s,%s)'
        denied('DOC.other_cannot_confirm',confirm,(other,d['credential'],template,'Annan elev'),'not_owned')
        for label,name in [('blank',' '),('outer_unicode_space','\u00a0Anna'),('bidi','Anna\u202e'),('overlong','A'*121),('decomposed','A\u0308sa')]:
            denied('DOC.invalid_name_'+label,confirm,(user,d['credential'],template,name))
        assert conn.execute('select count(*) from app.credential_document_revisions where credential_id=%s',(d['credential'],)).fetchone()[0]==0
        ok('DOC.invalid_confirm_rolls_back_revision_and_outbox')
        rev=conn.execute(confirm,(user,d['credential'],template,"Åsa-Marie O'Neill")).fetchone()[0]
        assert conn.execute('select state from app.credential_document_render_jobs where revision_id=%s',(rev,)).fetchone()[0]=='pending'
        assert conn.execute('select * from app.dpp_document_read_snapshot(%s,%s)',(user,rev)).fetchone()==("Åsa-Marie O'Neill",None)
        ok('DOC.owner_confirm_atomic_revision_snapshot_outbox')
        denied('DOC.generic_admin_not_owner','select * from app.dpp_document_read_snapshot(%s,%s)',(admin,rev),'not_accessible')
        denied('DOC.template_version_immutable',"update app.credential_document_templates set renderer_version='v2' where id=%s",(template,),'immutable')
        denied('DOC.snapshot_immutable',"update app.credential_document_snapshots set student_name_snapshot='Other' where revision_id=%s",(rev,),'immutable')
        denied('DOC.ready_requires_media',"update app.credential_document_revisions set state='ready' where id=%s",(rev,),'ready_media_required')
        media=uuid4()
        conn.execute("insert into app.media_assets(id,media_type,purpose,original_object_path,ingest_format,playback_object_path,playback_format,state,content_hash,content_hash_algorithm) values(%s,'document','credential_document','synthetic/original.pdf','pdf','synthetic/playback.pdf','pdf','ready',%s,'sha256')",(media,'f'*64))
        with conn.transaction(force_rollback=True):
            conn.execute("select set_config('request.jwt.claim.sub',%s,true)",(str(user),))
            conn.execute("select set_config('request.jwt.claims',%s,true)",(json.dumps({'sub':str(user),'role':'authenticated'}),))
            conn.execute('set local role authenticated')
            assert conn.execute('select count(*) from app.media_assets where id=%s',(media,)).fetchone()[0]==0
        ok('DOC.authenticated_owner_JWT_cannot_select_private_media_metadata')
        denied('DOC.media_hash_must_match','insert into app.credential_document_media_usage(revision_id,media_id,personal_file_sha256) values(%s,%s,%s)',(rev,media,'e'*64),'media_mismatch')
        conn.execute('insert into app.credential_document_media_usage(revision_id,media_id,personal_file_sha256) values(%s,%s,%s)',(rev,media,'f'*64))
        conn.execute("update app.credential_document_revisions set state='ready' where id=%s",(rev,))
        conn.execute("update app.credential_document_render_jobs set state='ready' where revision_id=%s",(rev,))
        denied('DOC.live_media_reference_cannot_disappear','delete from app.credential_document_media_usage where revision_id=%s',(rev,),'purge_required')
        request='select app.dpp_document_request_correction(%s,%s,%s,%s,%s)'
        cmd=uuid4(); corr=conn.execute(request,(user,d['credential'],1,'Åsa O’Neill',cmd)).fetchone()[0]
        assert conn.execute(request,(user,d['credential'],1,'Åsa O’Neill',cmd)).fetchone()[0]==corr
        denied('DOC.changed_command_rejected',request,(user,d['credential'],1,'Ändrad',cmd),'command_conflict')
        denied('DOC.generic_admin_cannot_decide','select app.dpp_document_decide_correction(%s,%s,true)',(admin,corr),'authority_required')
        ob=uuid4()
        conn.execute("insert into app.credential_document_operator_bindings(id,user_id,person_key,authenticated_authority_ref,registered_by) values(%s,%s,'person:owner','synthetic-authenticated-binding',%s)",(ob,admin,d['teacher']))
        denied('DOC.binding_without_case_denied','select app.dpp_document_decide_correction(%s,%s,true)',(admin,corr),'authority_required')
        with conn.transaction(force_rollback=True):
            conn.execute("insert into app.credential_document_operator_cases(correction_id,binding_id,opened_at,expires_at) values(%s,%s,clock_timestamp()-interval '2 hours',clock_timestamp()-interval '1 hour')",(corr,ob))
            denied('DOC.expired_case_denied','select app.dpp_document_decide_correction(%s,%s,true)',(admin,corr),'authority_required')
        conn.execute("insert into app.credential_document_operator_cases(correction_id,binding_id,expires_at) values(%s,%s,statement_timestamp()+interval '1 hour')",(corr,ob))
        rev2=conn.execute('select app.dpp_document_decide_correction(%s,%s,true)',(admin,corr)).fetchone()[0]
        assert conn.execute('select revision_no,previous_revision_id from app.credential_document_revisions where id=%s',(rev2,)).fetchone()==(2,rev)
        assert conn.execute('select state from app.credential_document_render_jobs where revision_id=%s',(rev,)).fetchone()[0]=='cancelled'
        assert conn.execute('select personal_purge_deadline=stopped_at+interval \'24 hours\' from app.credential_document_barriers where revision_id=%s',(rev,)).fetchone()[0]
        ok('DOC.case_scoped_correction_supersedes_and_stops_old_job')
        denied('DOC.superseded_snapshot_inaccessible','select * from app.dpp_document_read_snapshot(%s,%s)',(user,rev),'not_accessible')
        denied('DOC.old_job_cannot_revive',"update app.credential_document_render_jobs set state='pending' where revision_id=%s",(rev,),'job_stopped')
        denied('DOC.pending_media_purge_cannot_disappear','delete from app.credential_document_media_purge_jobs where media_id=%s',(media,),'purge_required')
        conn.execute('select app.dpp_document_ack_media_deleted(%s)',(media,))
        assert not conn.execute('select 1 from app.credential_document_media_usage where media_id=%s',(media,)).fetchone()
        assert not conn.execute('select 1 from app.credential_document_media_purge_jobs where media_id=%s',(media,)).fetchone()
        ok('DOC.media_owner_ack_clears_hash_and_reference_not_external_byte_proof')
        conn.execute('select app.dpp_document_purge_due()')
        assert not conn.execute('select 1 from app.credential_document_snapshots where revision_id=%s',(rev,)).fetchone()
        assert not conn.execute('select 1 from app.credential_document_correction_names where correction_id=%s',(corr,)).fetchone()
        assert conn.execute('select 1 from app.credential_document_snapshots where revision_id=%s',(rev2,)).fetchone()
        denied('DOC.restore_old_body_denied','insert into app.credential_document_snapshots(revision_id,student_name_snapshot) values(%s,\'Restored\')',(rev,),'body_stopped')
        assert conn.execute('select status::text,title from app.credentials where id=%s',(d['credential'],)).fetchone()==('active','Synthetic Diploma')
        ok('DOC.purge_separates_personal_body_from_immutable_credential_and_barrier')
        conn.execute("update app.dpp_practice_bookings set status='cancelled',cancelled_at=clock_timestamp(),cancelled_by_subject_id=%s where id=%s",(other,d['booking']))
        conn.execute("update app.auth_subjects set deletion_state='deletion_requested',deletion_requested_at=statement_timestamp() where user_id=%s",(user,))
        denied('DOC.account_close_immediate_denial','select * from app.dpp_document_read_snapshot(%s,%s)',(user,rev2),'not_accessible')
        denied('DOC.account_close_prevents_jobs',"update app.credential_document_render_jobs set state='pending' where revision_id=%s",(rev2,),'job_stopped')
        conn.execute('select app.dpp_document_purge_due()')
        assert not conn.execute('select 1 from app.credential_document_snapshots where revision_id=%s',(rev2,)).fetchone()
        assert conn.execute('select 1 from app.credential_document_revisions where id=%s',(rev2,)).fetchone()
        ok('DOC.account_close_purges_name_retains_revision')
    if connect is None: raise AssertionError('Fresh-connection factory required for DOC lock proof')
    f=seed_core(conn); owner=f['user']; actor=UUID(int=1)
    assert actor.int<owner.int
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,'synthetic-doc-lock-owner@example.test','admin','completed')",(actor,))
    conn.execute("update app.dpp_practice_bookings set status='cancelled',cancelled_at=clock_timestamp(),cancelled_by_subject_id=%s where id=%s",(f['other'],f['booking']))
    tpl=uuid4(); binding=uuid4()
    conn.execute("insert into app.credential_document_templates(id,course_family_id,template_id,template_version,package_id,package_sha256,pdf_member,pdf_sha256,renderer_version,renderer_sha256,font_sha256,approved_title,examiner_signature_name,education_variant_ref,compatibility_approved,compatibility_evidence_ref) values(%s,%s,'synthetic-race','v1','synthetic-package',%s,'template.pdf',%s,'renderer-v1',%s,%s,'Synthetic Diploma','Synthetic Teacher','synthetic-education',true,'synthetic-compatibility')",(tpl,f['family'],'1'*64,'2'*64,'3'*64,'4'*64))
    first=conn.execute('select app.dpp_document_confirm(%s,%s,%s,%s)',(owner,f['credential'],tpl,'Synthetic Initial')).fetchone()[0]
    first_case=conn.execute('select app.dpp_document_request_correction(%s,%s,1,%s,%s)',(owner,f['credential'],'Synthetic Corrected',uuid4())).fetchone()[0]
    conn.execute("insert into app.credential_document_operator_bindings(id,user_id,person_key,authenticated_authority_ref,registered_by) values(%s,%s,'person:owner','synthetic-race-authority',%s)",(binding,actor,f['admin']))
    conn.execute("insert into app.credential_document_operator_cases(correction_id,binding_id,expires_at) values(%s,%s,clock_timestamp()+interval '1 hour')",(first_case,binding))
    second=conn.execute('select app.dpp_document_decide_correction(%s,%s,true)',(actor,first_case)).fetchone()[0]
    assert conn.execute('select confirmed_by from app.credential_document_revisions where id=%s',(second,)).fetchone()[0]==actor
    racing_case=conn.execute('select app.dpp_document_request_correction(%s,%s,2,%s,%s)',(owner,f['credential'],'Synthetic Third',uuid4())).fetchone()[0]
    conn.execute("insert into app.credential_document_operator_cases(correction_id,binding_id,expires_at) values(%s,%s,clock_timestamp()+interval '1 hour')",(racing_case,binding))
    closure=connect(); correction=connect()
    try:
        for c in (closure,correction):
            c.execute("set statement_timeout='5s'")
            c.execute("set deadlock_timeout='100ms'")
            c.execute('begin')
        closure_pid=closure.execute('select pg_backend_pid()').fetchone()[0]
        correction_pid=correction.execute('select pg_backend_pid()').fetchone()[0]
        closure.execute('select user_id from app.auth_subjects where user_id=%s for update',(owner,))
        correction.execute('select user_id from app.auth_subjects where user_id=%s for update',(actor,))
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(correction.execute,'select app.dpp_document_decide_correction(%s,%s,true)',(actor,racing_case))
            deadline=time.monotonic()+3
            while closure_pid not in conn.execute('select pg_blocking_pids(%s)',(correction_pid,)).fetchone()[0]:
                if pending.done(): raise AssertionError('Correction failed before reaching learner lock')
                if time.monotonic()>deadline: raise AssertionError('Correction did not wait on the learner lock')
                time.sleep(0.01)
            try:
                closure.execute("update app.auth_subjects set deletion_state='deletion_requested',deletion_requested_at=clock_timestamp() where user_id=%s",(owner,))
                closure.execute('commit')
            finally:
                # Release learner even if an old regressed implementation deadlocks.
                closure.rollback()
            try: pending.result(timeout=5)
            except psycopg.Error as exc:
                assert 'document_case_authority_required' in str(exc),str(exc)
            else: raise AssertionError('Correction passed after committed account closure')
        assert conn.execute('select stop_reason from app.credential_document_revisions where id=%s',(second,)).fetchone()[0]=='account_closed'
        assert conn.execute('select count(*) from app.credential_document_revisions where credential_id=%s',(f['credential'],)).fetchone()[0]==2
        assert conn.execute('select state from app.credential_document_corrections where id=%s',(racing_case,)).fetchone()[0]=='expired'
        ok('DOC.two_sessions_closure_does_not_lock_historical_signer_or_deadlock')
    finally:
        closure.rollback();correction.rollback();closure.close();correction.close()
    cases.extend(run_conflict_tests(conn,connect=connect))
    return cases
