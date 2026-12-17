
from psycopg.rows import dict_row

UNRESOLVED_CREATION_STATES = ("pending", "awaiting_probe_closure", "escalated")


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


async def display_name(conn, user_id):
    row = await one(conn, "select display_name from app.profiles where user_id=%s", (user_id,))
    return row["display_name"] if row else None


# --- command journal (C5A-A11) -------------------------------------------------

async def command(conn, actor, command_id):
    return await one(
        conn, "select * from app.connect_commands where actor_id=%s and id=%s", (actor, command_id)
    )


async def record_command(conn, command_id, actor, operation, request_hmac, key_id, result_ref):
    await conn.execute(
        "insert into app.connect_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) values(%s,%s,%s,%s,%s,%s)",
        (command_id, actor, operation, request_hmac, key_id, result_ref),
    )


# --- creations and attempts (C5A-A02) ---------------------------------------------

async def creation(conn, creation_id):
    return await one(conn, "select * from app.connect_creations where id=%s", (creation_id,))


async def unresolved_creation(conn, user_id, mode):
    return await one(
        conn,
        "select * from app.connect_creations where user_id=%s and mode=%s and state=any(%s::text[])",
        (user_id, mode, list(UNRESOLVED_CREATION_STATES)),
    )


async def latest_live_creation(conn, user_id, mode):
    return await one(
        conn,
        """select * from app.connect_creations where user_id=%s and mode=%s and state<>'cancelled'
            order by reserved_at desc, id desc limit 1""",
        (user_id, mode),
    )


async def insert_creation(conn, user_id, *, origin, mode, configuration_version, state,
                          yes_event_id=None, probe_operation_ref=None):
    return await one(
        conn,
        """insert into app.connect_creations(user_id,request_ref,metadata_ref,origin,yes_event_id,probe_operation_ref,
             configuration_version,mode,state)
           values(%s,gen_random_uuid(),gen_random_uuid(),%s,%s,%s,%s,%s,%s) returning *""",
        (user_id, origin, yes_event_id, probe_operation_ref, configuration_version, mode, state),
    )


async def set_creation_state(conn, creation_id, state, *, escalation_ref=None):
    terminal = state in ("completed", "cancelled")
    return await one(
        conn,
        """update app.connect_creations set state=%s,
             completed_at=case when %s then coalesce(completed_at, clock_timestamp()) else completed_at end,
             escalation_ref=coalesce(%s, escalation_ref)
            where id=%s returning *""",
        (state, terminal, escalation_ref, creation_id),
    )


async def mark_creation_sent(conn, creation_id):
    await conn.execute(
        "update app.connect_creations set sent_at=coalesce(sent_at, clock_timestamp()) where id=%s", (creation_id,)
    )


async def attempts(conn, creation_id):
    return await many(
        conn,
        "select * from app.connect_creation_attempts where creation_id=%s order by attempt_no, occurred_at, id",
        (creation_id,),
    )


async def prefill_email(conn, user_id):
    row = await one(conn, "select email from auth.users where id=%s for share", (user_id,))
    return row["email"] if row else None


async def insert_attempt(conn, creation_id, *, attempt_no, operation, status_class, escalation_ref=None, attempt_id=None):
    return await one(
        conn,
        """insert into app.connect_creation_attempts(id,creation_id,attempt_no,operation,status_class,escalation_ref)
           values(coalesce(%s::uuid,gen_random_uuid()),%s,%s,%s,%s,%s) returning *""",
        (attempt_id, creation_id, attempt_no, operation, status_class, escalation_ref),
    )


async def pending_creations(conn, *, limit=100):
    return await many(
        conn,
        "select * from app.connect_creations where state='pending' order by reserved_at, id limit %s",
        (limit,),
    )


async def awaiting_probe_closure_creations(conn, *, limit=100):
    return await many(
        conn,
        "select * from app.connect_creations where state='awaiting_probe_closure' order by reserved_at, id limit %s",
        (limit,),
    )


async def escalated_creations(conn, *, limit=100):
    return await many(
        conn,
        "select * from app.connect_creations where state='escalated' order by reserved_at, id limit %s",
        (limit,),
    )


# --- bindings (C5A-A01) ----------------------------------------------------------

async def binding(conn, binding_id):
    return await one(conn, "select * from app.connect_account_bindings where id=%s", (binding_id,))


async def open_binding(conn, user_id, mode):
    return await one(
        conn,
        "select * from app.connect_account_bindings where user_id=%s and mode=%s and closed_at is null",
        (user_id, mode),
    )


async def latest_ja_fact_binding(conn, user_id, mode):
    return await one(
        conn,
        """select * from app.connect_account_bindings where user_id=%s and mode=%s and origin='ja_fact'
            order by bound_at desc, id desc limit 1""",
        (user_id, mode),
    )


async def bindings(conn, user_id, mode):
    return await many(
        conn,
        "select * from app.connect_account_bindings where user_id=%s and mode=%s order by bound_at, id",
        (user_id, mode),
    )


async def binding_by_account(conn, provider_account_id, mode):
    return await one(
        conn,
        "select * from app.connect_account_bindings where provider_account_id=%s and mode=%s",
        (provider_account_id, mode),
    )


async def insert_binding(conn, *, user_id, provider_account_id, mode, configuration_version, origin,
                         creation_id, yes_event_id=None, yes_occurred_at=None):
    return await one(
        conn,
        """insert into app.connect_account_bindings(user_id,provider_account_id,mode,configuration_version,origin,
             creation_id,yes_event_id,yes_occurred_at)
           values(%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (user_id, provider_account_id, mode, configuration_version, origin, creation_id, yes_event_id, yes_occurred_at),
    )


async def close_binding(conn, binding_id, reason):
    return await one(
        conn,
        "update app.connect_account_bindings set closed_at=clock_timestamp(), close_reason=%s where id=%s and closed_at is null returning *",
        (reason, binding_id),
    )


async def open_bindings(conn, *, limit=500):
    return await many(
        conn,
        "select * from app.connect_account_bindings where closed_at is null order by bound_at, id limit %s",
        (limit,),
    )


async def subjects_in_operator_scope(conn):
    """Subjects with a binding (any) or a creation that is not cancelled (C5A-S03f)."""
    return await many(
        conn,
        """select user_id from app.connect_account_bindings
           union
           select user_id from app.connect_creations where state<>'cancelled'""",
    )


# --- link commands (C5A-A03) ------------------------------------------------------

async def insert_link_command(conn, command_id, user_id, binding_id, context):
    return await one(
        conn,
        "insert into app.connect_link_commands(command_id,user_id,binding_id,context) values(%s,%s,%s,%s) returning *",
        (command_id, user_id, binding_id, context),
    )


async def link_command(conn, command_id):
    return await one(conn, "select * from app.connect_link_commands where command_id=%s", (command_id,))


async def latest_link_command(conn, user_id):
    return await one(
        conn,
        "select * from app.connect_link_commands where user_id=%s order by issued_at desc, command_id desc limit 1",
        (user_id,),
    )


# --- account events (C5A-A04) -------------------------------------------------------

async def account_event(conn, event_id):
    return await one(conn, "select * from app.connect_account_events where event_id=%s", (event_id,))


async def insert_account_event(conn, *, event_id, event_type, provider_account_id, mode, api_version,
                               outcome_class, content_sha256=None):
    return await one(
        conn,
        """insert into app.connect_account_events(event_id,event_type,provider_account_id,mode,api_version,outcome_class,content_sha256)
           values(%s,%s,%s,%s,%s,%s,%s) returning *""",
        (event_id, event_type, provider_account_id, mode, api_version, outcome_class, content_sha256),
    )


async def unprocessed_recorded_events(conn, *, limit=100):
    return await many(
        conn,
        """select e.* from app.connect_account_events e
            where e.outcome_class='recorded'
              and not exists(select from app.connect_consumer_positions p where p.source='account_event' and p.event_ref=e.event_id)
            order by e.received_at, e.event_id limit %s""",
        (limit,),
    )


# --- readiness observations (C5A-A05) -------------------------------------------------

async def insert_observation(conn, binding_id, facts, *, read_started_at, source, source_event_id=None):
    return await one(
        conn,
        """insert into app.connect_readiness_observations(binding_id,readiness_class,card_payments_status,transfers_status,
             requirements_due_count,requirements_class,has_disabled_reason,read_started_at,source,source_event_id)
           values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (binding_id, facts["readiness_class"], facts["card_payments_status"], facts["transfers_status"],
         facts["requirements_due_count"], facts["requirements_class"], facts["has_disabled_reason"],
         read_started_at, source, source_event_id),
    )


async def current_observation(conn, binding_id):
    return await one(
        conn,
        """select o.* from app.connect_readiness_current c
             join app.connect_readiness_observations o on o.id=c.observation_id where c.binding_id=%s""",
        (binding_id,),
    )


async def set_current_observation(conn, binding_id, observation_id):
    current = await current_observation(conn, binding_id)
    if current is None:
        await conn.execute(
            "insert into app.connect_readiness_current(binding_id,observation_id) values(%s,%s)",
            (binding_id, observation_id),
        )
        return True
    candidate = await one(conn, "select id, read_started_at from app.connect_readiness_observations where id=%s", (observation_id,))
    if (candidate["read_started_at"], str(candidate["id"])) < (current["read_started_at"], str(current["id"])):
        return False
    await conn.execute(
        "update app.connect_readiness_current set observation_id=%s where binding_id=%s",
        (observation_id, binding_id),
    )
    return True


# --- tax id status (C5A-A06) -----------------------------------------------------------

async def insert_tax_observation(conn, binding_id, status, source_ref):
    return await one(
        conn,
        "insert into app.connect_tax_observations(binding_id,status,source_ref) values(%s,%s,%s) returning *",
        (binding_id, status, source_ref),
    )


async def latest_tax_observation(conn, binding_id):
    return await one(
        conn,
        "select * from app.connect_tax_observations where binding_id=%s order by observed_at desc, id desc limit 1",
        (binding_id,),
    )


# --- dormancy and activity (C5A-A07, C5A-A14) -------------------------------------------

async def dormancy_end(conn, binding_id):
    return await one(
        conn,
        "select * from app.connect_dormancy_events where binding_id=%s order by occurred_at desc, id desc limit 1",
        (binding_id,),
    )


async def dormancy_events(conn, binding_id):
    return await many(
        conn,
        "select * from app.connect_dormancy_events where binding_id=%s order by occurred_at, id",
        (binding_id,),
    )


async def insert_dormancy_event(conn, binding_id, *, action, cause, anchor_at):
    return await one(
        conn,
        "insert into app.connect_dormancy_events(binding_id,action,cause,anchor_at) values(%s,%s,%s,%s) returning *",
        (binding_id, action, cause, anchor_at),
    )


async def last_activity(conn, user_id):
    return await one(conn, "select * from app.connect_last_activity where user_id=%s", (user_id,))


async def has_open_binding(conn, user_id):
    row = await one(conn, "select exists(select from app.connect_account_bindings where user_id=%s and closed_at is null) as x", (user_id,))
    return bool(row["x"])


async def record_activity(conn, user_id, at):
    """Latest logged-in visit per subject; the substrate refuses inactive subjects and backwards time."""
    await conn.execute(
        """insert into app.connect_last_activity(user_id,last_activity_at) values(%s,%s)
           on conflict (user_id) do update set last_activity_at=greatest(app.connect_last_activity.last_activity_at, excluded.last_activity_at)""",
        (user_id, at),
    )


async def latest_revocation_at(conn, user_id):
    row = await one(
        conn,
        """select max(e.created_at) as at from app.credential_events e join app.credentials c on c.id=e.credential_id
            where c.user_id=%s and e.event::text='revoked'""",
        (user_id,),
    )
    return row["at"] if row else None


async def has_active_credential(conn, user_id):
    row = await one(
        conn, "select exists(select from app.credentials where user_id=%s and status='active'::app.credential_status) as x", (user_id,)
    )
    return bool(row["x"])


async def has_any_credential(conn, user_id):
    row = await one(conn, "select exists(select from app.credentials where user_id=%s) as x", (user_id,))
    return bool(row["x"])



async def authority_chain(conn, recipient_id):
    return await many(
        conn,
        "select * from app.connect_authority_events where recipient_id=%s order by recorded_at, id",
        (recipient_id,),
    )


async def authority_end(conn, recipient_id):
    return await one(
        conn,
        """select e.* from app.connect_authority_events e
            where e.recipient_id=%s and not exists(select from app.connect_authority_events n where n.previous_event_id=e.id)""",
        (recipient_id,),
    )


async def insert_authority_event(conn, *, recipient_id, action, previous_event_id, decision_ref, registered_by):
    return await one(
        conn,
        """insert into app.connect_authority_events(recipient_id,action,previous_event_id,decision_owner,decision_ref,registered_by)
           values(%s,%s,%s,'person:owner',%s,%s) returning *""",
        (recipient_id, action, previous_event_id, decision_ref, registered_by),
    )


async def authority_event_by_decision_ref(conn, decision_ref):
    return await one(conn, "select * from app.connect_authority_events where decision_ref=%s", (decision_ref,))


async def insert_admission(conn, *, operator_id, binding_id, authority_event_id, projection_kind):
    return await one(
        conn,
        """insert into app.connect_operator_admissions(operator_id,binding_id,authority_event_id,projection_kind)
           values(%s,%s,%s,%s) returning id""",
        (operator_id, binding_id, authority_event_id, projection_kind),
    )


# --- reviews (C5A-A08) ------------------------------------------------------------------

async def reviews(conn, binding_id):
    return await many(
        conn, "select * from app.connect_reviews where binding_id=%s order by decided_at, id", (binding_id,)
    )


async def review(conn, review_id):
    return await one(conn, "select * from app.connect_reviews where id=%s", (review_id,))


async def insert_review(conn, *, binding_id, dormancy_event_id, operator_id, authority_event_id, outcome,
                        command_id, activity_anchor_at, review_id=None):
    return await one(
        conn,
        """insert into app.connect_reviews(id,binding_id,dormancy_event_id,operator_id,authority_event_id,outcome,command_id,activity_anchor_at)
           values(coalesce(%s,gen_random_uuid()),%s,%s,%s,%s,%s,%s,%s) returning *""",
        (review_id, binding_id, dormancy_event_id, operator_id, authority_event_id, outcome, command_id, activity_anchor_at),
    )


# --- closure cases, causes and decisions (C5A-A13, C5A-A09) ------------------------------------

async def open_case(conn, binding_id):
    return await one(
        conn, "select * from app.connect_closure_cases where binding_id=%s and closed_at is null", (binding_id,)
    )


async def case(conn, case_id):
    return await one(conn, "select * from app.connect_closure_cases where id=%s", (case_id,))


async def insert_case(conn, binding_id):
    return await one(conn, "insert into app.connect_closure_cases(binding_id) values(%s) returning *", (binding_id,))


async def close_case(conn, case_id, outcome):
    return await one(
        conn,
        "update app.connect_closure_cases set closed_at=clock_timestamp(), outcome=%s where id=%s and closed_at is null returning *",
        (outcome, case_id),
    )


async def open_cases(conn, *, limit=500):
    return await many(
        conn,
        """select c.*, b.user_id from app.connect_closure_cases c join app.connect_account_bindings b on b.id=c.binding_id
            where c.closed_at is null order by c.opened_at, c.id limit %s""",
        (limit,),
    )


async def causes(conn, case_id):
    return await many(
        conn, "select * from app.connect_closure_causes where case_id=%s order by opened_at, id", (case_id,)
    )


async def cause_by_source(conn, case_id, cause, source_ref):
    return await one(
        conn,
        "select * from app.connect_closure_causes where case_id=%s and cause=%s and source_ref=%s",
        (case_id, cause, source_ref),
    )


async def insert_cause(conn, case_id, *, cause, source_ref, review_id=None, command_id=None):
    return await one(
        conn,
        """insert into app.connect_closure_causes(case_id,cause,source_ref,review_id,command_id)
           values(%s,%s,%s,%s,%s) returning *""",
        (case_id, cause, source_ref, review_id, command_id),
    )


async def withdraw_cause(conn, cause_id, *, withdrawal_command_id=None):
    return await one(
        conn,
        """update app.connect_closure_causes set withdrawn_at=clock_timestamp(), withdrawal_command_id=%s
            where id=%s and withdrawn_at is null returning *""",
        (withdrawal_command_id, cause_id),
    )


async def decisions(conn, binding_id):
    return await many(
        conn, "select * from app.connect_account_decisions where binding_id=%s order by decided_at, id", (binding_id,)
    )


async def decision(conn, decision_id):
    return await one(conn, "select * from app.connect_account_decisions where id=%s", (decision_id,))


async def decision_causes(conn, decision_id):
    return await many(
        conn,
        """select c.* from app.connect_decision_causes d join app.connect_closure_causes c on c.id=d.cause_id
            where d.decision_id=%s order by c.opened_at, c.id""",
        (decision_id,),
    )


async def insert_decision(conn, *, binding_id, case_id, operator_id, authority_event_id, kind, command_id,
                          execution_outcome, cause_ids, decision_id=None):
    row = await one(
        conn,
        """insert into app.connect_account_decisions(id,binding_id,case_id,operator_id,authority_event_id,kind,command_id,execution_outcome)
           values(coalesce(%s,gen_random_uuid()),%s,%s,%s,%s,%s,%s,%s) returning *""",
        (decision_id, binding_id, case_id, operator_id, authority_event_id, kind, command_id, execution_outcome),
    )
    for cause_id in cause_ids:
        await conn.execute(
            "insert into app.connect_decision_causes(decision_id,cause_id) values(%s,%s)", (row["id"], cause_id)
        )
    return row


# --- consumer positions (C5A-A12) ---------------------------------------------------------

async def position(conn, source, event_ref):
    return await one(
        conn, "select * from app.connect_consumer_positions where source=%s and event_ref=%s", (source, str(event_ref))
    )


async def insert_position(conn, source, event_ref):
    await conn.execute(
        "insert into app.connect_consumer_positions(source,event_ref) values(%s,%s) on conflict do nothing",
        (source, str(event_ref)),
    )


async def unprocessed_choice_events(conn, *, limit=100):
    return await many(
        conn,
        """select e.* from app.pro_choice_events e
            where not exists(select from app.connect_consumer_positions p where p.source='pro_choice' and p.event_ref=e.id::text)
            order by e.occurred_at, e.id limit %s""",
        (limit,),
    )


async def unprocessed_suspension_events(conn, *, limit=100):
    return await many(
        conn,
        """select e.* from app.pro_status_events e
            where (e.to_status='suspended' or e.from_status='suspended')
              and not exists(select from app.connect_consumer_positions p where p.source='pro_status' and p.event_ref=e.id::text)
            order by e.occurred_at, e.id limit %s""",
        (limit,),
    )
