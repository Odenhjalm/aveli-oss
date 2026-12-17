
import re
from pathlib import Path
from uuid import uuid4

import psycopg

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = ROOT / "backend/supabase/baseline_v2_slots/V2_0193_connect_decision_guard_errata.sql"
TARGET = "app.dpp_pc_decision_guard()"
_SOURCE = CANDIDATE.read_text(encoding="utf-8")
BEFORE_TEXT = re.search(r"\$before\$(.*?)\$before\$", _SOURCE, re.S).group(1)
AFTER_TEXT = re.search(r"\$after\$(.*?)\$after\$", _SOURCE, re.S).group(1)
CLIENT_ROLES = ("public", "anon", "authenticated", "service_role")


def _check(records, name, fn):
    try:
        fn()
        records.append({"id": "slot193." + name, "status": "PASS"})
    except Exception as exc:  # noqa: BLE001 - the record carries the failure class
        records.append({"id": "slot193." + name, "status": "FAIL", "detail": f"{type(exc).__name__}: {str(exc)[:400]}"})


# --- fixtures: the smallest graph the guard reads (subjects, binding, grant, dormancy, case, command) ---

def _subject(conn, role):
    user_id = uuid4()
    email = f"slot193-{role}-{user_id.hex[:8]}@example.test"
    conn.execute("insert into auth.users(id,email,encrypted_password,created_at,updated_at) values(%s,%s,'test-hash',now(),now())", (user_id, email))
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')", (user_id, email, role))
    return user_id


def _binding(conn, user_id):
    """A probe-origin creation and its binding: no Yes fact, no Pro rows are needed for the guard."""
    creation = conn.execute(
        "insert into app.connect_creations(user_id,request_ref,metadata_ref,origin,probe_operation_ref,configuration_version,mode,state,sent_at,completed_at) "
        "values(%s,gen_random_uuid(),gen_random_uuid(),'probe',gen_random_uuid(),'slot193-proof','test','completed',clock_timestamp(),clock_timestamp()) returning id",
        (user_id,),
    ).fetchone()[0]
    return conn.execute(
        "insert into app.connect_account_bindings(user_id,provider_account_id,mode,configuration_version,origin,creation_id) "
        "values(%s,%s,'test','slot193-proof','probe',%s) returning id",
        (user_id, "acct_" + uuid4().hex[:16], creation),
    ).fetchone()[0]


def _grant(conn, recipient, registrar):
    return conn.execute(
        "insert into app.connect_authority_events(recipient_id,action,previous_event_id,decision_owner,decision_ref,registered_by) "
        "values(%s,'grant',null,'person:owner',%s,%s) returning id",
        (recipient, "slot193-proof#" + str(uuid4()), registrar),
    ).fetchone()[0]


def _dormancy(conn, binding, action="start"):
    return conn.execute(
        "insert into app.connect_dormancy_events(binding_id,action,cause,anchor_at) values(%s,%s,%s,now()) returning id",
        (binding, action, "inactivity" if action == "start" else "new_activity"),
    ).fetchone()[0]


def _case(conn, binding, *, closed=False):
    case = conn.execute("insert into app.connect_closure_cases(binding_id) values(%s) returning id", (binding,)).fetchone()[0]
    if closed:
        conn.execute("update app.connect_closure_cases set closed_at=clock_timestamp(),outcome='causes_lapsed' where id=%s", (case,))
    return case


def _command(conn, actor, operation):
    return conn.execute(
        "insert into app.connect_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) "
        "values(gen_random_uuid(),%s,%s,decode(repeat('ab',32),'hex'),'slot193',gen_random_uuid()) returning id",
        (actor, operation),
    ).fetchone()[0]


def _graph(conn):
    learner, admin, registrar = _subject(conn, "learner"), _subject(conn, "admin"), _subject(conn, "admin")
    binding = _binding(conn, learner)
    return {"learner": learner, "admin": admin, "registrar": registrar, "binding": binding,
            "grant": _grant(conn, admin, registrar), "dormancy": _dormancy(conn, binding), "case": _case(conn, binding)}


def _insert_review(conn, g, *, operator=None, grant=None, dormancy=None, binding=None):
    return conn.execute(
        "insert into app.connect_reviews(binding_id,dormancy_event_id,operator_id,authority_event_id,outcome,command_id,activity_anchor_at) "
        "values(%s,%s,%s,%s,'retain',%s,now()) returning id",
        (binding or g["binding"], dormancy or g["dormancy"], operator or g["admin"], grant or g["grant"], _command(conn, operator or g["admin"], "review")),
    ).fetchone()[0]


def _insert_decision(conn, g, *, operator=None, grant=None, case=None, binding=None):
    return conn.execute(
        "insert into app.connect_account_decisions(binding_id,case_id,operator_id,authority_event_id,kind,command_id,execution_outcome) "
        "values(%s,%s,%s,%s,'retain_after_local_closure',%s,'retained') returning id",
        (binding or g["binding"], case or g["case"], operator or g["admin"], grant or g["grant"], _command(conn, operator or g["admin"], "decision")),
    ).fetchone()[0]


def _refused(conn, fn, exception, needle):
    """The refused insert runs in its own savepoint so the enclosing fixture transaction survives."""
    try:
        with conn.transaction():
            fn()
    except exception as exc:
        assert needle in str(exc), str(exc)[:200]
        return
    raise AssertionError("row accepted: expected " + needle)



def run_predecessor(conn):
    records = []

    def review_refused_by_defect():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            _refused(conn, lambda: _insert_review(conn, g), psycopg.errors.UndefinedColumn, 'record "new" has no field "case_id"')
    _check(records, "predecessor.review_refused_by_defect", review_refused_by_defect)

    def decision_refused_by_defect():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            _refused(conn, lambda: _insert_decision(conn, g), psycopg.errors.UndefinedColumn, 'record "new" has no field "dormancy_event_id"')
    _check(records, "predecessor.decision_refused_by_defect", decision_refused_by_defect)

    def predecessor_text_is_the_expected_branch():
        source = conn.execute("select pg_get_functiondef(%s::regprocedure)", (TARGET,)).fetchone()[0]
        assert source.count(BEFORE_TEXT) == 1 and AFTER_TEXT not in source
    _check(records, "predecessor.function_text_is_the_unmodified_branch", predecessor_text_is_the_expected_branch)
    return records


# --- the candidate 193 -------------------------------------------------------------------------

def run(conn):
    records = []

    def shape():
        source = conn.execute("select pg_get_functiondef(%s::regprocedure)", (TARGET,)).fetchone()[0]
        assert source.count(AFTER_TEXT) == 1 and BEFORE_TEXT not in source
        triggers = {r[0] for r in conn.execute(
            "select tgname from pg_trigger where tgfoid=%s::regprocedure and not tgisinternal", (TARGET,)).fetchall()}
        assert triggers == {"pro_review_decision_guard", "pro_status_event_guard", "connect_review_guard", "connect_decision_guard"}, triggers
        for role in CLIENT_ROLES:
            assert not conn.execute("select has_function_privilege(%s,%s,'execute')", (role, TARGET)).fetchone()[0], role
        comment = conn.execute("select obj_description(%s::regprocedure,'pg_proc')", (TARGET,)).fetchone()[0]
        assert comment and "Slot 0193" in comment
    _check(records, "shape_nested_blocks_triggers_and_no_client_execute", shape)

    def review_accepted():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            review = _insert_review(conn, g)
            got = conn.execute("select binding_id,dormancy_event_id,outcome from app.connect_reviews where id=%s", (review,)).fetchone()
            assert got == (g["binding"], g["dormancy"], "retain")
    _check(records, "review_with_dormancy_start_and_current_grant_is_accepted", review_accepted)

    def review_wrong_binding_dormancy_refused():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            other = _binding(conn, _subject(conn, "learner"))
            _refused(conn, lambda: _insert_review(conn, g, dormancy=_dormancy(conn, other)), psycopg.errors.RaiseException, "connect_dormancy_mismatch")
            _refused(conn, lambda: _insert_review(conn, g, dormancy=_dormancy(conn, g["binding"], action="end")), psycopg.errors.RaiseException, "connect_dormancy_mismatch")
    _check(records, "review_dormancy_of_other_binding_or_end_event_is_connect_dormancy_mismatch", review_wrong_binding_dormancy_refused)

    def decision_accepted():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            decision = _insert_decision(conn, g)
            got = conn.execute("select binding_id,case_id,kind,execution_outcome from app.connect_account_decisions where id=%s", (decision,)).fetchone()
            assert got == (g["binding"], g["case"], "retain_after_local_closure", "retained")
    _check(records, "decision_with_open_case_and_current_grant_is_accepted", decision_accepted)

    def decision_closed_or_foreign_case_refused():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            conn.execute("update app.connect_closure_cases set closed_at=clock_timestamp(),outcome='causes_lapsed' where id=%s", (g["case"],))
            _refused(conn, lambda: _insert_decision(conn, g), psycopg.errors.RaiseException, "connect_case_mismatch")
            other = _binding(conn, _subject(conn, "learner"))
            _refused(conn, lambda: _insert_decision(conn, g, case=_case(conn, other)), psycopg.errors.RaiseException, "connect_case_mismatch")
    _check(records, "decision_closed_case_or_other_bindings_case_is_connect_case_mismatch", decision_closed_or_foreign_case_refused)

    def operator_without_current_grant_refused():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            stranger = _subject(conn, "admin")
            _refused(conn, lambda: _insert_review(conn, g, operator=stranger), psycopg.errors.RaiseException, "connect_operator_not_authorized")
            _refused(conn, lambda: _insert_decision(conn, g, operator=stranger), psycopg.errors.RaiseException, "connect_operator_not_authorized")
            revoke = conn.execute(
                "insert into app.connect_authority_events(recipient_id,action,previous_event_id,decision_owner,decision_ref,registered_by) "
                "values(%s,'revoke',%s,'person:owner',%s,%s) returning id", (g["admin"], g["grant"], "slot193-proof#" + str(uuid4()), g["registrar"])).fetchone()[0]
            assert revoke
            _refused(conn, lambda: _insert_review(conn, g), psycopg.errors.RaiseException, "connect_operator_not_authorized")
            _refused(conn, lambda: _insert_decision(conn, g), psycopg.errors.RaiseException, "connect_operator_not_authorized")
    _check(records, "operator_without_current_grant_is_connect_operator_not_authorized_in_both_tables", operator_without_current_grant_refused)

    def non_admin_recipient_refused():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            teacher = _subject(conn, "teacher")
            grant = _grant(conn, teacher, g["registrar"])
            _refused(conn, lambda: _insert_review(conn, g, operator=teacher, grant=grant), psycopg.errors.RaiseException, "connect_operator_not_authorized")
            _refused(conn, lambda: _insert_decision(conn, g, operator=teacher, grant=grant), psycopg.errors.RaiseException, "connect_operator_not_authorized")
    _check(records, "grant_to_non_admin_never_authorizes", non_admin_recipient_refused)

    def pro_status_branch_unchanged():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            _refused(conn, lambda: conn.execute(
                "insert into app.pro_status_events(user_id,previous_event_id,from_status,to_status,cause_kind,other_source_ref) "
                "values(%s,null,'applied','active','activation',gen_random_uuid())", (g["learner"],)),
                psycopg.errors.RaiseException, "pro_status_predecessor_conflict")
    _check(records, "pro_status_events_branch_unchanged", pro_status_branch_unchanged)

    def pro_review_branch_unchanged():
        with conn.transaction(force_rollback=True):
            g = _graph(conn)
            reviewer = _subject(conn, "admin")
            command = conn.execute(
                "insert into app.pro_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) "
                "values(gen_random_uuid(),%s,'review',decode(repeat('ab',32),'hex'),'slot193',gen_random_uuid()) returning id", (reviewer,)).fetchone()[0]
            grant = conn.execute(
                "insert into app.pro_review_authority_events(recipient_id,action,previous_event_id,decision_owner,statement_id,decision_document_ref,"
                "decision_document_bytes,document_sha256,statement_sha256,source_commit,signed_expected_previous,registration_proof_ref,registered_by) "
                "values(%s,'grant',null,'person:owner',gen_random_uuid(),'slot193-proof',decode('00','hex'),repeat('a',64),repeat('b',64),repeat('c',40),null,gen_random_uuid(),%s) returning id",
                (g["admin"], g["registrar"])).fetchone()[0]
            _refused(conn, lambda: conn.execute(
                "insert into app.pro_review_decisions(user_id,application_id,reviewer_id,authority_event_id,outcome,expected_revision,command_id,conflict_clear,conflict_checked_at) "
                "values(%s,null,%s,%s,'approve',1,%s,true,now())", (g["learner"], reviewer, grant, command)),
                psycopg.errors.RaiseException, "pro_review_not_authorized")
    _check(records, "pro_review_decisions_branch_unchanged", pro_review_branch_unchanged)
    return records
