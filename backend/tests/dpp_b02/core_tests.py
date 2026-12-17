"""Synthetic assessment setup shared by the practice fixtures."""
from uuid import uuid4
import json, hashlib
from datetime import datetime, timezone, timedelta
from psycopg.types.json import Jsonb
HI_REF = 'c3-reflection:00000000-0000-4000-8000-000000000201:sha256:0859808be27d5fb497e505f3d8f8d08b4c5dca359a405345b52a6ea00627905d'
POLICY = 'DPP-A12-RETENTION-2026-10-29-v1'


def seed_core(conn, *, template_ref=None, definition_json=None, policy_ref=POLICY, family_id=None, policy_kind='legacy_unique_recipients', minimum_unique_recipients=1):
    keys = 'teacher admin learner recipient family course lesson assessment version attempt credential template draft requirement_version round pin session session_revision slot booking conduct_event start_command'.split()
    d = {k: uuid4() for k in keys}
    if family_id is not None:
        d['family'] = family_id
    d.update(user=d['learner'], provider=d['learner'], other=d['recipient'])
    d['policy_ref'] = policy_ref
    d['policy_kind'] = policy_kind
    minimum = minimum_unique_recipients if policy_kind in ('legacy_unique_recipients','teacher_set_recipients') else None
    now = datetime.now(timezone.utc)
    d['starts_at'], d['ends_at'] = now + timedelta(days=1), now + timedelta(days=1, minutes=30)
    with conn.transaction():
        for who, role in [('teacher','teacher'),('admin','admin'),('learner','learner'),('recipient','learner')]:
            conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')", (d[who],f'{d[who]}@example.invalid',role))
        conn.execute("insert into app.course_families(id,name,teacher_id) values(%s,'Synthetic B02 Family',%s)",(d['family'],d['teacher']))
        conn.execute("insert into app.assessment_family_protocols(family_id) values(%s)",(d['family'],))
        conn.execute("insert into app.courses(id,teacher_id,title,slug,course_group_id,group_position) values(%s,%s,'Synthetic Course',%s,%s,0)",(d['course'],d['teacher'],str(d['course']),d['family']))
        conn.execute("insert into app.lessons(id,course_id,lesson_title,position) values(%s,%s,'Synthetic Lesson',1)",(d['lesson'],d['course']))
        conn.execute("insert into app.assessments(id,course_family_id,scope,title,served_question_count,author_user_id) values(%s,%s,'family','Synthetic Exam',20,%s)",(d['assessment'],d['family'],d['teacher']))
        conn.execute("insert into app.assessment_versions(id,assessment_id,version,published_at,published_by,question_bank_hash,lesson_ids,operator_approved_by,operator_approved_at) values(%s,%s,1,%s,%s,%s,%s,%s,%s)",(d['version'],d['assessment'],now,d['teacher'],'a'*64,[d['lesson']],d['admin'],now))
        conn.execute("insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,started_at,submitted_at,correct_count,passed,conduct_accepted_at) values(%s,%s,%s,%s,20,%s,%s,20,true,%s)",(d['attempt'],d['learner'],d['version'],[uuid4() for _ in range(20)],now-timedelta(minutes=1),now,now))
        conn.execute("insert into app.assessment_conduct_acceptances(attempt_id,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind) values(%s,1,'synthetic-b02','sv-SE',%s,'synthetic-proof',%s,'direct')",(d['attempt'],'b'*64,now))
        conn.execute("insert into app.assessment_diploma_attempt_states(attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref) values(%s,%s,%s,false,'new','synthetic:b02')",(d['attempt'],d['learner'],d['family']))
        conn.execute("insert into app.assessment_attempt_commands(user_id,command_id,action,request_hash,attempt_id,resolution,original_http_status) values(%s,%s,'start',%s,%s,'started',201)",(d['learner'],d['start_command'],'e'*64,d['attempt']))
        conn.execute("insert into app.credential_definitions(course_family_id,title,title_status,title_approved_by,title_approved_at,examiner_user_id,examiner_signature_name,family_assessment_id,quality_assurance_confirmed_by,quality_assurance_confirmed_at,active) values(%s,'Synthetic Diploma','approved',%s,%s,%s,'Synthetic Teacher',%s,%s,%s,true)",(d['family'],d['admin'],now,d['teacher'],d['assessment'],d['admin'],now))
        conn.execute("insert into app.credentials(id,user_id,course_family_id,title,examiner_signature_name,assessment_attempt_id,assessment_version_id,conduct_accepted_at,enrollment_source_provenance,credential_number) values(%s,%s,%s,'Synthetic Diploma','Synthetic Teacher',%s,%s,%s,'purchase',%s)",(d['credential'],d['learner'],d['family'],d['attempt'],d['version'],now,'AV-2026-'+str(int(d['credential'])%1000000).zfill(6)))
        conn.execute("insert into app.credential_events(credential_id,event) values(%s,'issued')",(d['credential'],))
        conn.execute("insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,retention_months,anchor_code,approved_at,actor_subject_id) values(%s,'A12','synthetic:test-policy',%s,12,'first_saved_at',%s,%s) on conflict(policy_ref) do nothing",(policy_ref,'c'*64,now,d['admin']))
        definition = definition_json or {'variants':[{'variant_id':'synthetic','fields':[{'field_id':'reflection','type':'text','required':True,'max_length':1000}]}]}
        d['definition_json'] = definition
        ref = template_ref or 'synthetic:'+str(d['template'])
        if conn.execute('select 1 from app.dpp_reflection_templates where definition_ref=%s',(ref,)).fetchone():
            ref = 'synthetic:'+str(d['template'])
        conn.execute("insert into app.dpp_reflection_templates(id,family_id,definition_ref,definition_sha256,definition_json,policy_ref,label,authority_ref) values(%s,%s,%s,%s,%s,%s,'Synthetic Template','synthetic:test')",(d['template'],d['family'],ref,hashlib.sha256(json.dumps(definition,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest(),Jsonb(definition),policy_ref))
        conn.execute("insert into app.dpp_requirement_drafts(id,family_id,revision,policy_kind,minimum_unique_recipients,required_duration_minutes,method_text,reflection_template_id,authored_by_subject_id) values(%s,%s,1,%s,%s,30,'Synthetic method',%s,%s)",(d['draft'],d['family'],policy_kind,minimum,d['template'],d['teacher']))
        conn.execute("insert into app.dpp_requirement_versions(id,family_id,version,draft_id,policy_kind,policy_ref,minimum_unique_recipients,required_duration_minutes,method_text,reflection_template_id,published_by_subject_id) values(%s,%s,1,%s,%s,'synthetic:policy',%s,30,'Synthetic method',%s,%s)",(d['requirement_version'],d['family'],d['draft'],policy_kind,minimum,d['template'],d['teacher']))
        conn.execute("insert into app.dpp_qualification_rounds(id,subject_id,family_id,ordinal,opening_kind,first_attempt_id,asmt_start_command_id) values(%s,%s,%s,1,'new_start',%s,%s)",(d['round'],d['learner'],d['family'],d['attempt'],d['start_command']))
        conn.execute("insert into app.dpp_requirement_pins(id,round_id,subject_id,family_id,version_id,passed_attempt_id) values(%s,%s,%s,%s,%s,%s)",(d['pin'],d['round'],d['learner'],d['family'],d['requirement_version'],d['attempt']))
        conn.execute("insert into app.dpp_practice_sessions(id,provider_subject_id,family_id,round_id,pin_id) values(%s,%s,%s,%s,%s)",(d['session'],d['learner'],d['family'],d['round'],d['pin']))
        conn.execute("insert into app.dpp_session_revisions(id,session_id,revision,mode,title,method_version_id,duration_minutes,practice_price_minor) values(%s,%s,1,'practice','Synthetic practice',%s,30,0)",(d['session_revision'],d['session'],d['requirement_version']))
        conn.execute("insert into app.dpp_practice_slots(id,session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes) values(%s,%s,%s,%s,%s at time zone 'Europe/Stockholm','Europe/Stockholm',extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60)",(d['slot'],d['session_revision'],d['starts_at'],d['ends_at'],d['starts_at'],d['starts_at'],d['starts_at']))
        conn.execute("insert into app.dpp_practice_bookings(id,provider_subject_id,recipient_subject_id,family_id,round_id,pin_id,session_revision_id,slot_id,starts_at,ends_at) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",(d['booking'],d['learner'],d['recipient'],d['family'],d['round'],d['pin'],d['session_revision'],d['slot'],d['starts_at'],d['ends_at']))
    return d


def _next_booking(conn,d,recipient,offset):
    slot,bid=uuid4(),uuid4()
    start=d['starts_at']+timedelta(days=offset);end=start+timedelta(minutes=30)
    conn.execute("insert into app.dpp_practice_slots(id,session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes) values(%s,%s,%s,%s,%s at time zone 'Europe/Stockholm','Europe/Stockholm',extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60)",(slot,d['session_revision'],start,end,start,start,start))
    conn.execute("insert into app.dpp_practice_bookings(id,provider_subject_id,recipient_subject_id,family_id,round_id,pin_id,session_revision_id,slot_id,starts_at,ends_at) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",(bid,d['provider'],recipient,d['family'],d['round'],d['pin'],d['session_revision'],slot,start,end))
    return bid


def _peer_credential(conn,d,subject):
    aid,cid,ev=uuid4(),uuid4(),uuid4();now=datetime.now(timezone.utc)
    with conn.transaction():
        conn.execute("insert into app.assessment_attempts(id,user_id,version_id,started_at,served_question_ids,question_count,submitted_at,correct_count,passed,conduct_accepted_at) values(%s,%s,%s,%s,%s,20,%s,20,true,%s)",(aid,subject,d['version'],now-timedelta(minutes=1),[uuid4() for _ in range(20)],now,now))
        conn.execute("insert into app.assessment_diploma_attempt_states(attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref) values(%s,%s,%s,false,'legacy','synthetic:b02-peer')",(aid,subject,d['family']))
        conn.execute("insert into app.assessment_conduct_acceptances(attempt_id,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind) values(%s,1,'synthetic-peer','sv-SE',%s,'synthetic-proof',%s,'direct')",(aid,'a'*64,now))
        conn.execute("insert into app.credentials(id,user_id,course_family_id,title,examiner_signature_name,assessment_attempt_id,assessment_version_id,conduct_accepted_at,enrollment_source_provenance,credential_number) values(%s,%s,%s,'Synthetic Diploma','Synthetic Teacher',%s,%s,%s,'purchase',%s)",(cid,subject,d['family'],aid,d['version'],now,'AV-2026-'+str(int(cid)%1000000).zfill(6)))
        conn.execute("insert into app.credential_events(id,credential_id,event) values(%s,%s,'issued')",(ev,cid))
    return cid,ev


def _response_fixture(conn,d,booking,branch='legacy',peer=None):
    """Synthetic logical observation times; proves relational R/Q durability, not live scheduling."""
    recipient,ended=conn.execute('select recipient_subject_id,ends_at from app.dpp_practice_bookings where id=%s',(booking,)).fetchone()
    aa,ra,event,receipt,cmd=uuid4(),uuid4(),uuid4(),uuid4(),uuid4();qa=qr=None
    received=ended+timedelta(minutes=1)
    with conn.transaction():
        for admission,checkpoint in [(aa,'accept'),(ra,'response')]:
            conn.execute("insert into app.dpp_recipient_admissions(id,booking_id,recipient_subject_id,checkpoint,checked_at,account_active,membership_source_ref,membership_source_kind,source_authority_ref) values(%s,%s,%s,%s,%s,true,%s,'free','synthetic:membership')",(admission,booking,recipient,checkpoint,received,recipient))
        if branch!='legacy':
            qa,qr=uuid4(),uuid4()
            for q,admission in [(qa,aa),(qr,ra)]:
                if branch=='teacher':
                    conn.execute("insert into app.dpp_recipient_qualifications(id,admission_id,policy_ref,branch,teacher_subject_id,role_observed,source_checked_at) values(%s,%s,'synthetic:policy','teacher',%s,'teacher',%s)",(q,admission,recipient,received))
                else:
                    conn.execute("insert into app.dpp_recipient_qualifications(id,admission_id,policy_ref,branch,credential_id,credential_event_id,source_checked_at) values(%s,%s,'synthetic:policy','diploma_peers',%s,%s,%s)",(q,admission,peer[0],peer[1],received))
        conn.execute("insert into app.dpp_response_events(id,booking_id,recipient_subject_id,round_id,admission_id,accept_admission_id,event_kind,session_received,session_satisfied,not_family_member,attestation_text_version,received_at) values(%s,%s,%s,%s,%s,%s,'answer',true,true,true,'synthetic:v1',%s)",(event,booking,recipient,d['round'],ra,aa,received))
        conn.execute("insert into app.dpp_commands(actor_subject_id,command_id,domain,operation,family_id,target_ref,binding_kind,bound_revision_ref,outcome_code,result_ref) values(%s,%s,'response','answer',%s,%s,'immutable_revision',%s,'received',%s)",(recipient,cmd,d['family'],booking,event,receipt))
        conn.execute("insert into app.dpp_response_receipts(id,actor_subject_id,command_id,response_event_id,booking_id,received_at,processing_state) values(%s,%s,%s,%s,%s,%s,'received_not_counted')",(receipt,recipient,cmd,event,booking,received))
    return dict(booking=booking,recipient=recipient,event=event,receipt=receipt,accept=aa,response=ra,qa=qa,qr=qr,branch=branch)


def _qualify(conn,d,r):
    eid=uuid4()
    conn.execute("insert into app.dpp_qualified_practice_evidence(id,booking_id,pin_id,round_id,recipient_subject_id,response_event_id,accept_admission_id,response_admission_id,branch,accept_qualification_id,response_qualification_id) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",(eid,r['booking'],d['pin'],d['round'],r['recipient'],r['event'],r['accept'],r['response'],r['branch'],r['qa'],r['qr']))
    return dict(r,evidence=eid)


def _pass_binding(conn,d):
    pid=uuid4()
    conn.execute("insert into app.dpp_pass_bindings(id,pin_id,attempt_id,conduct_attempt_id,assessment_version_id,passed_at,enrollment_source_provenance,definition_family_id,definition_active_at_pass,title,examiner_subject_id,examiner_signature_name,title_approved_by_subject_id,title_approved_at,qa_confirmed_by_subject_id,qa_confirmed_at,operator_approved_by_subject_id,operator_approved_at) select %s,%s,a.id,a.id,a.version_id,a.submitted_at,'purchase',df.course_family_id,true,df.title,df.examiner_user_id,df.examiner_signature_name,df.title_approved_by,df.title_approved_at,df.quality_assurance_confirmed_by,df.quality_assurance_confirmed_at,v.operator_approved_by,v.operator_approved_at from app.assessment_attempts a join app.assessment_versions v on v.id=a.version_id join app.credential_definitions df on df.course_family_id=%s where a.id=%s",(pid,d['pin'],d['family'],d['attempt']))
    return pid


def _freeze_issuance(conn,d,pid,evidence):
    with conn.transaction():
        conn.execute("insert into app.dpp_issuance_bindings(credential_id,round_id,pass_binding_id,issued_event_id) select %s,%s,%s,id from app.credential_events where credential_id=%s and event='issued'",(d['credential'],d['round'],pid,d['credential']))
        for r in evidence:
            conn.execute("insert into app.dpp_issuance_branch_evidence(credential_id,branch,recipient_subject_id,evidence_id) values(%s,%s,%s,%s)",(d['credential'],r['branch'],r['recipient'],r['evidence']))
