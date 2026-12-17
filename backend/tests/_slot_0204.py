"""Synthetic source/identity cases for the teacher Connect origin."""
from uuid import uuid4
import psycopg


def subject(conn, role="teacher"):
    uid = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')", (uid, f"{uid}@example.test", role))
    return uid


def creation(conn, user, origin="teacher_request", mode="test"):
    uid = uuid4()
    conn.execute("insert into app.connect_creations(id,user_id,request_ref,metadata_ref,origin,probe_operation_ref,configuration_version,mode,state) values(%s,%s,%s,%s,%s,%s,'synthetic-v1',%s,'pending')",
                 (uid,user,uuid4(),uuid4(),origin,uuid4() if origin=="probe" else None,mode))
    return uid


def bind(conn,user,cid,origin="teacher_request",mode="test"):
    bid=uuid4()
    conn.execute("insert into app.connect_account_bindings(id,user_id,provider_account_id,mode,configuration_version,origin,creation_id) values(%s,%s,%s,%s,'synthetic-v1',%s,%s)",
                 (bid,user,'acct_'+uuid4().hex,mode,origin,cid))
    return bid


def existing_rows(conn):
    user=subject(conn,"learner");cid=creation(conn,user,"probe");bid=bind(conn,user,cid,"probe")
    return user,cid,bid


def snapshot(conn, ids):
    return [conn.execute(f"select to_jsonb(t) from app.{table} t where {key}=%s", (uid,)).fetchone()[0]
            for table,key,uid in zip(("auth_subjects","connect_creations","connect_account_bindings"),("user_id","id","id"),ids)]


def run(conn):
    cases=[]
    def proof(name): cases.append({"case":name,"status":"PASS"})
    def refused(call, message=None):
        try:
            with conn.transaction():call()
        except psycopg.Error as exc:
            if message:assert message in str(exc),type(exc).__name__
        else:raise AssertionError("expected refusal")
    with conn.transaction(force_rollback=True):
        teacher=subject(conn)
        cid=creation(conn,teacher)
        proof("active_teacher_request_without_pro_yes")
        refused(lambda:creation(conn,teacher))
        proof("one_unresolved_reservation_per_mode")
        for role in ("learner","admin"):
            other=subject(conn,role)
            refused(lambda:creation(conn,other),"connect_teacher_required")
            proof(role+"_cannot_create_teacher_origin")
        conn.execute("update app.auth_subjects set role='learner' where user_id=%s",(teacher,))
        refused(lambda:creation(conn,teacher,mode="live"),"connect_teacher_required")
        proof("role_loss_blocks_new_teacher_creation")
        bid=bind(conn,teacher,cid)
        proof("unknown_outcome_can_bind_original_after_role_loss")
        refused(lambda:conn.execute("update app.connect_creations set request_ref=%s where id=%s",(uuid4(),cid)),"connect_creation_identity_pinned")
        refused(lambda:conn.execute("update app.connect_account_bindings set origin='probe' where id=%s",(bid,)),"connect_creation_binding_mismatch")
        proof("request_and_binding_identity_immutable")
        command=uuid4()
        conn.execute("insert into app.connect_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) values(%s,%s,'link',%s,'test-key',%s)",(command,teacher,b'x'*32,bid))
        conn.execute("insert into app.connect_link_commands(command_id,user_id,binding_id,context) values(%s,%s,%s,'teacher_settings')",(command,teacher,bid))
        proof("teacher_settings_link_receipt")
        refused(lambda:conn.execute("update app.connect_link_commands set context='anything' where command_id=%s",(command,)))
        proof("context_enum_remains_closed")
        learner=subject(conn,"learner");probe=creation(conn,learner,'probe');bind(conn,learner,probe,'probe')
        proof("existing_probe_origin_unchanged")
    return cases
