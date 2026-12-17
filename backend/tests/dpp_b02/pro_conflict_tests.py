"""Focused real-DB C4 teacher-conflict relation proofs; all synthetic subjects."""
from uuid import uuid4
from core_tests import seed_core

def run(conn,connect=None):
    cases=[]
    def proof(name,value):
        assert value,name
        cases.append({'id':name,'status':'PASS'})
    f=seed_core(conn)
    check=lambda reviewer,subject:conn.execute('select app.dpp_pro_has_teacher_conflict(%s,%s)',(reviewer,subject)).fetchone()[0]
    proof('C4.conflict_unrelated_not_invented',not check(f['admin'],f['recipient']))
    proof('C4.conflict_self_denied',check(f['recipient'],f['recipient']))
    proof('C4.conflict_credential_or_attempt_family_owner',check(f['teacher'],f['learner']))
    # Recipient has no enrollment and no credential, only a real family-final attempt.
    conn.execute("insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,started_at) values(%s,%s,%s,%s,20,clock_timestamp())",(uuid4(),f['recipient'],f['version'],[uuid4() for _ in range(20)]))
    proof('C4.conflict_attempt_without_pass_credential_or_enrollment',check(f['teacher'],f['recipient']))
    old=uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,'learner','completed')",(old,str(old)+'@example.test'))
    conn.execute('insert into app.enrollment_repair_identities(enrollment_id,user_id,course_id) values(%s,%s,%s)',(uuid4(),old,f['course']))
    try:
        with conn.transaction():check(f['teacher'],old)
    except Exception as exc:assert 'pro_conflict_source_unknown' in str(exc)
    else:raise AssertionError('lost enrollment origin was silently treated as explicit or absent')
    proof('C4.historical_enrollment_unknown_origin_fails_closed',True)
    reach=uuid4();enrollment=uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,'learner','completed')",(reach,str(reach)+'@example.test'))
    intro=uuid4();lesson=uuid4()
    conn.execute("insert into app.memberships(user_id,status,source,effective_at) values(%s,'active','free',clock_timestamp())",(reach,))
    conn.execute("insert into app.courses(id,teacher_id,title,slug,course_group_id,group_position,required_enrollment_source,drip_enabled,drip_interval_days) values(%s,%s,'Synthetic reach-only intro',%s,%s,1,'intro',true,7)",(intro,f['teacher'],str(intro),f['family']))
    conn.execute("insert into app.lessons(id,course_id,lesson_title,position) values(%s,%s,'Synthetic intro lesson',1)",(lesson,intro))
    conn.execute("select app.canonical_create_course_enrollment(%s,%s,%s,'intro',clock_timestamp(),'reach_only')",(enrollment,reach,intro))
    assert conn.execute('select source::text,enrollment_origin::text from app.course_enrollments where id=%s',(enrollment,)).fetchone()==('intro','reach_only')
    conn.execute('insert into app.enrollment_repair_identities(enrollment_id,user_id,course_id) values(%s,%s,%s)',(enrollment,reach,intro))
    proof('C4.reach_only_is_not_teacher_conflict_even_with_repair_identity',not check(f['teacher'],reach))
    return cases
