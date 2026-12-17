create table app.assessment_attempt_protocol_control (
  id smallint primary key check (id=1),
  protocol_version integer not null check (protocol_version=1),
  enforced_at timestamptz,
  activation_ref text,
  activation_digest text,
  activated_by uuid references app.auth_subjects(user_id),
  constraint assessment_protocol_activation_complete check (
    (enforced_at is null and activation_ref is null and activation_digest is null and activated_by is null)
    or (enforced_at is not null and activation_ref is not null and btrim(activation_ref)<>''
        and activation_digest is not null and activation_digest ~ '^[0-9a-f]{64}$' and activated_by is not null)
  )
);
insert into app.assessment_attempt_protocol_control(id,protocol_version) values(1,1);

create table app.assessment_family_protocols (
  family_id uuid primary key references app.course_families(id) on delete cascade,
  created_at timestamptz not null default clock_timestamp()
);
insert into app.assessment_family_protocols(family_id) select id from app.course_families;

create table app.assessment_diploma_attempt_states (
  attempt_id uuid primary key references app.assessment_attempts(id),
  user_id uuid not null references app.auth_subjects(user_id),
  course_family_id uuid not null references app.course_families(id),
  is_open boolean not null,
  registered_at timestamptz not null default clock_timestamp(),
  registration_kind text not null check(registration_kind in ('new','legacy')),
  registration_ref text not null check(btrim(registration_ref)<>'')
);
create unique index assessment_diploma_one_open on app.assessment_diploma_attempt_states(user_id,course_family_id) where is_open;
create index assessment_diploma_history on app.assessment_diploma_attempt_states(user_id,course_family_id,attempt_id);
create index assessment_diploma_family on app.assessment_diploma_attempt_states(course_family_id);

create table app.assessment_attempt_closures (
  attempt_id uuid primary key references app.assessment_attempts(id),
  reason text not null check(reason in ('voluntary_cancel','legacy_parallel','version_retired')),
  closed_at timestamptz not null default clock_timestamp(),
  recorded_at timestamptz not null default clock_timestamp(),
  actor_user_id uuid references app.auth_subjects(user_id),
  retirement_version_id uuid references app.assessment_version_retirements(version_id),
  transition_ref text,
  transition_digest text,
  retained_attempt_id uuid references app.assessment_attempts(id),
  constraint assessment_closure_reason_fields check (
    (reason='voluntary_cancel' and actor_user_id is not null and retirement_version_id is null
       and transition_ref is null and transition_digest is null and retained_attempt_id is null)
    or (reason='version_retired' and retirement_version_id is not null and transition_ref is null
       and transition_digest is null and retained_attempt_id is null)
    or (reason='legacy_parallel' and retirement_version_id is null and transition_ref is not null
       and btrim(transition_ref)<>'' and transition_digest is not null and transition_digest ~ '^[0-9a-f]{64}$')
  )
);
create index assessment_closure_retirement on app.assessment_attempt_closures(retirement_version_id) where retirement_version_id is not null;
create index assessment_closure_retained on app.assessment_attempt_closures(retained_attempt_id) where retained_attempt_id is not null;
create index assessment_closure_actor on app.assessment_attempt_closures(actor_user_id);

create table app.assessment_attempt_commands (
  user_id uuid not null references app.auth_subjects(user_id),
  command_id uuid not null,
  action text not null check(action in ('start','cancel')),
  request_hash text not null check(request_hash ~ '^[0-9a-f]{64}$'),
  attempt_id uuid not null references app.assessment_attempts(id),
  resolution text not null check(resolution in ('started','resumed','cancelled','already_terminal')),
  recorded_at timestamptz not null default clock_timestamp(),
  original_http_status integer not null check(original_http_status in (200,201)),
  primary key(user_id,command_id),
  constraint assessment_command_resolution check (
    (action='start' and resolution='started' and original_http_status=201)
    or (action='start' and resolution='resumed' and original_http_status=200)
    or (action='cancel' and resolution in ('cancelled','already_terminal') and original_http_status=200)
  )
);
create index assessment_command_attempt on app.assessment_attempt_commands(attempt_id);

create table app.assessment_conduct_acceptances (
  attempt_id uuid primary key references app.assessment_attempts(id),
  text_version integer not null check(text_version>0),
  bundle_id text not null check(btrim(bundle_id)<>''),
  locale text not null check(btrim(locale)<>''),
  bundle_hash text not null check(bundle_hash ~ '^[0-9a-f]{64}$'),
  ratification_id text not null check(btrim(ratification_id)<>''),
  accepted_at timestamptz not null,
  recorded_at timestamptz not null default clock_timestamp(),
  evidence_kind text not null check(evidence_kind in ('direct','historical_verified')),
  source_ref text,
  constraint assessment_conduct_historical_source check (
    evidence_kind<>'historical_verified' or (source_ref is not null and btrim(source_ref)<>'')
  )
);

create table app.aveli_conduct_bank_owner (
  id smallint primary key check(id=1), created_at timestamptz not null default clock_timestamp()
);
insert into app.aveli_conduct_bank_owner(id) values(1);
create table app.aveli_conduct_bank_versions (
  version integer primary key check(version>0),
  status text not null check(status in ('draft','published')),
  created_at timestamptz not null default clock_timestamp(),
  sealed_at timestamptz,
  published_by uuid references app.auth_subjects(user_id),
  question_ids uuid[],
  bank_hash text,
  evidence_kind text not null check(evidence_kind in ('direct','legacy_observed')),
  source_ref text,
  constraint aveli_bank_seal_fields check (
    (status='draft' and sealed_at is null and published_by is null and question_ids is null and bank_hash is null)
    or (status='published' and sealed_at is not null and question_ids is not null and cardinality(question_ids)>0
      and bank_hash is not null and bank_hash ~ '^[0-9a-f]{64}$'
      and (evidence_kind<>'direct' or published_by is not null))
  ),
  constraint aveli_bank_legacy_source check (
    evidence_kind<>'legacy_observed' or (source_ref is not null and btrim(source_ref)<>'')
  )
);
create unique index aveli_one_bank_draft on app.aveli_conduct_bank_versions((true)) where status='draft';
create index aveli_bank_publisher on app.aveli_conduct_bank_versions(published_by);

create table app.assessment_review_submissions (
  id uuid primary key default gen_random_uuid(),
  original_assessment_id uuid not null,
  original_version_id uuid not null,
  submitted_by uuid not null references app.auth_subjects(user_id),
  submitted_at timestamptz not null default clock_timestamp(),
  revision_format text not null check(revision_format='diploma-review-jsonb-v1'),
  revision_hash text not null check(revision_hash ~ '^[0-9a-f]{64}$'),
  snapshot jsonb not null check(jsonb_typeof(snapshot)='object')
);
create index assessment_review_submission_version on app.assessment_review_submissions(original_version_id,submitted_at,id);
create index assessment_review_submission_assessment on app.assessment_review_submissions(original_assessment_id);
create index assessment_review_submitter on app.assessment_review_submissions(submitted_by);

create table app.assessment_review_events (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references app.assessment_review_submissions(id),
  previous_event_id uuid references app.assessment_review_events(id),
  event_type text not null check(event_type in ('requested','approved','withdrawn','returned','invalidated','published')),
  actor_user_id uuid references app.auth_subjects(user_id),
  occurred_at timestamptz not null default clock_timestamp(),
  command_id uuid,
  request_hash text,
  reason text,
  reviewed_question_ids uuid[],
  source_ref text,
  constraint assessment_review_event_command check (
    (event_type='invalidated' and command_id is null and request_hash is null
      and source_ref is not null and btrim(source_ref)<>'')
    or (event_type<>'invalidated' and actor_user_id is not null and command_id is not null
      and request_hash is not null and request_hash ~ '^[0-9a-f]{64}$')
  ),
  constraint assessment_review_return_reason check (
    event_type<>'returned' or (reason is not null and btrim(reason)<>'')
  ),
  constraint assessment_review_root check ((event_type='requested')=(previous_event_id is null))
);
create unique index assessment_review_one_successor on app.assessment_review_events(previous_event_id) where previous_event_id is not null;
create unique index assessment_review_one_root on app.assessment_review_events(submission_id) where event_type='requested';
create unique index assessment_review_command on app.assessment_review_events(actor_user_id,command_id) where command_id is not null;
create index assessment_review_events_history on app.assessment_review_events(submission_id,occurred_at,id);

create table app.assessment_review_heads (
  assessment_version_id uuid primary key references app.assessment_versions(id) on delete cascade,
  submission_id uuid not null references app.assessment_review_submissions(id),
  last_event_id uuid not null references app.assessment_review_events(id),
  state text not null check(state in ('requested','approved','withdrawn','returned','invalidated','published')),
  updated_at timestamptz not null default clock_timestamp()
);
create index assessment_review_head_submission on app.assessment_review_heads(submission_id);
create index assessment_review_head_event on app.assessment_review_heads(last_event_id);

create function app.assessment_protocol_is_enforced() returns boolean
language sql stable set search_path=pg_catalog,app as $$
  select enforced_at is not null from app.assessment_attempt_protocol_control where id=1
$$;
create function app.assessment_lock_protocol() returns boolean
language plpgsql set search_path=pg_catalog,app as $$
declare v_enforced boolean;
begin
  select enforced_at is not null into strict v_enforced from app.assessment_attempt_protocol_control where id=1 for share;
  return v_enforced;
end $$;
create function app.assessment_lock_family(p_family_id uuid) returns void
language plpgsql set search_path=pg_catalog,app as $$
begin
  perform family_id from app.assessment_family_protocols where family_id=p_family_id for update;
  if not found and app.assessment_protocol_is_enforced() then
    raise exception 'assessment_family_protocol_missing' using errcode='23514';
  end if;
end $$;
create function app.assessment_protocol_barrier() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  perform app.assessment_lock_protocol();
  return null;
end $$;
create function app.assessment_evidence_append_only() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  raise exception 'assessment_evidence_immutable: %',tg_table_name using errcode='23514';
end $$;
create function app.assessment_jsonb_sha256(p_value jsonb) returns text
language sql immutable strict set search_path=pg_catalog,app as $$
  select encode(sha256(convert_to(p_value::text,'UTF8')),'hex')
$$;

create function app.assessment_assert_question_structure(p_kind text,p_scope text,p_prompt text,p_options jsonb,p_correct jsonb)
returns void language plpgsql set search_path=pg_catalog,app as $$
declare v_option jsonb; v_key jsonb; v_seen integer[]:='{}'; v_index integer; v_n integer;
begin
  if p_scope is null or p_scope not in ('lesson','course','family')
     or p_kind is null or p_kind not in ('single','multi','boolean') or p_prompt is null or p_prompt !~ '[^[:space:]]'
     or jsonb_typeof(p_options) is distinct from 'array' or jsonb_typeof(p_correct) is distinct from 'array' then
    raise exception 'assessment_integrity_invalid' using errcode='23514';
  end if;
  v_n:=jsonb_array_length(p_options);
  if p_kind='boolean' then
    if p_scope not in ('lesson','course') or v_n<>2 or not (p_options @> '[true,false]'::jsonb) then
      raise exception 'assessment_integrity_invalid' using errcode='23514';
    end if;
  else
    if v_n<4 then raise exception 'assessment_integrity_invalid' using errcode='23514'; end if;
    for v_option in select value from jsonb_array_elements(p_options) loop
      if jsonb_typeof(v_option)<>'string' or (v_option #>> '{}') !~ '[^[:space:]]' then
        raise exception 'assessment_integrity_invalid' using errcode='23514';
      end if;
    end loop;
  end if;
  if jsonb_array_length(p_correct)=0 or (p_kind in ('single','boolean') and jsonb_array_length(p_correct)<>1) then
    raise exception 'assessment_integrity_invalid' using errcode='23514';
  end if;
  for v_key in select value from jsonb_array_elements(p_correct) loop
    if jsonb_typeof(v_key)<>'number' or v_key::text !~ '^[0-9]+$' or length(v_key::text)>9 then
      raise exception 'assessment_integrity_invalid' using errcode='23514';
    end if;
    v_index:=(v_key::text)::integer;
    if v_index>=v_n or v_index=any(v_seen) then raise exception 'assessment_integrity_invalid' using errcode='23514'; end if;
    v_seen:=array_append(v_seen,v_index);
  end loop;
end $$;

create function app.assessment_assert_question_pair(p_question_id uuid,p_aveli boolean default false,p_validate_source boolean default true)
returns void language plpgsql set search_path=pg_catalog,app as $$
declare v_q record; v_correct jsonb; v_lesson uuid; v_course uuid; v_family uuid;
  v_doc jsonb;v_block jsonb;v_index integer;v_by_id integer;v_field text;v_raw jsonb;
begin
  if p_aveli then
    select q.kind::text,q.prompt,q.options into v_q from app.aveli_conduct_questions q where q.id=p_question_id;
    if not found then return; end if;
    select correct into v_correct from app.aveli_conduct_answer_keys where question_id=p_question_id;
    perform app.assessment_assert_question_structure(v_q.kind,'family',v_q.prompt,v_q.options,v_correct);
  else
    select q.*,a.scope::text as question_scope,a.course_family_id,a.course_id,a.lesson_id into v_q
      from app.assessment_questions q join app.assessment_versions v on v.id=q.version_id
      join app.assessments a on a.id=v.assessment_id where q.id=p_question_id;
    if not found then return; end if;
    select correct into v_correct from app.assessment_answer_keys where question_id=p_question_id;
    perform app.assessment_assert_question_structure(v_q.kind::text,v_q.question_scope,v_q.prompt,v_q.options,v_correct);
    if not p_validate_source then return; end if;
    if v_q.authored_by_authority::text<>'teacher'
      or coalesce(v_q.source_block_ref->>'lesson_id','') !~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$' then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
    v_lesson:=(v_q.source_block_ref->>'lesson_id')::uuid;
    select l.course_id,c.course_group_id into v_course,v_family from app.lessons l join app.courses c on c.id=l.course_id where l.id=v_lesson;
    if not found or v_family is distinct from v_q.course_family_id
      or (v_q.question_scope='lesson' and v_lesson is distinct from v_q.lesson_id)
      or (v_q.question_scope='course' and v_course is distinct from v_q.course_id) then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
    if v_q.question_scope='family' and not exists(select 1 from app.lessons l join app.courses c on c.id=l.course_id
      where l.id=v_lesson and not l.retired and c.visibility='public' and c.required_enrollment_source='purchase') then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
    if not (v_q.source_block_ref ?| array['block','block_index','block_id']) then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
    select content_document into v_doc from app.lesson_contents where lesson_id=v_lesson;
    if jsonb_typeof(v_doc->'blocks') is distinct from 'array' then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
    foreach v_field in array array['block','block_index'] loop
      if v_q.source_block_ref ? v_field then
        v_raw:=v_q.source_block_ref->v_field;
        if jsonb_typeof(v_raw)<>'number' or v_raw::text !~ '^[0-9]+$' or length(v_raw::text)>9 then
          raise exception 'assessment_source_invalid' using errcode='23514';
        end if;
        if v_index is not null and v_index<>(v_raw::text)::integer then
          raise exception 'assessment_source_invalid' using errcode='23514';
        end if;
        v_index:=(v_raw::text)::integer;
      end if;
    end loop;
    if v_q.source_block_ref ? 'block_id' then
      if jsonb_typeof(v_q.source_block_ref->'block_id')<>'string' or btrim(v_q.source_block_ref->>'block_id')='' then
        raise exception 'assessment_source_invalid' using errcode='23514';
      end if;
      select min(ord-1)::integer into v_by_id from jsonb_array_elements(v_doc->'blocks') with ordinality b(value,ord)
        where value->>'id'=v_q.source_block_ref->>'block_id'
        having count(*)=1;
      if v_by_id is null or (v_index is not null and v_index<>v_by_id) then
        raise exception 'assessment_source_invalid' using errcode='23514';
      end if;
      v_index:=v_by_id;
    end if;
    v_block:=v_doc->'blocks'->v_index;
    if v_index is null or jsonb_typeof(v_block) is distinct from 'object' then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
  end if;
end $$;

create function app.assessment_question_pair_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_old uuid;v_new uuid;v_aveli boolean:=tg_table_name like 'aveli_%';
begin
  if not app.assessment_protocol_is_enforced() then return null; end if;
  if tg_op<>'INSERT' then v_old:=coalesce((to_jsonb(old)->>'question_id')::uuid,(to_jsonb(old)->>'id')::uuid); end if;
  if tg_op<>'DELETE' then v_new:=coalesce((to_jsonb(new)->>'question_id')::uuid,(to_jsonb(new)->>'id')::uuid); end if;
  if v_old is not null then perform app.assessment_assert_question_pair(v_old,v_aveli); end if;
  if v_new is not null and v_new is distinct from v_old then perform app.assessment_assert_question_pair(v_new,v_aveli); end if;
  return null;
end $$;

create function app.aveli_bank_hash_v1(p_version integer) returns text
language sql stable set search_path=pg_catalog,app set timezone='UTC' as $$
  select app.assessment_jsonb_sha256(jsonb_build_object('format','aveli-bank-jsonb-v1','questions',
    coalesce(jsonb_agg(jsonb_build_object('id',q.id,'position',q.position,'kind',q.kind,'prompt',q.prompt,
      'options',q.options,'explanation',q.explanation,'correct',k.correct,'approved_by',q.approved_by,
      'approved_at',q.approved_at) order by q.position,q.id),'[]'::jsonb)))
  from app.aveli_conduct_questions q left join app.aveli_conduct_answer_keys k on k.question_id=q.id
  where q.version=p_version
$$;
create function app.assessment_aveli_seal_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  perform id from app.aveli_conduct_bank_owner where id=1 for update;
  if tg_op='DELETE' then
    if old.status='published' or exists(select 1 from app.aveli_conduct_questions where version=old.version) then
      raise exception 'aveli_bank_sealed_or_referenced' using errcode='23514';
    end if;
    return old;
  end if;
  if tg_op='UPDATE' and (old.status='published' or new.version<>old.version or new.created_at<>old.created_at
    or new.evidence_kind<>old.evidence_kind or new.source_ref is distinct from old.source_ref) then
    raise exception 'aveli_bank_immutable' using errcode='23514';
  end if;
  if new.status='published' and new.evidence_kind='direct' and not exists (
    select 1 from app.auth_subjects where user_id=new.published_by and role='admin' and deletion_state='active') then
    raise exception 'aveli_publisher_invalid' using errcode='23514';
  end if;
  return new;
end $$;
create function app.assessment_assert_aveli_seal(p_version integer) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare v_head app.aveli_conduct_bank_versions; v_ids uuid[];v_q uuid;
begin
  select * into v_head from app.aveli_conduct_bank_versions where version=p_version;
  if not found then
    if app.assessment_protocol_is_enforced() and exists(select 1 from app.aveli_conduct_questions where version=p_version) then
      raise exception 'aveli_bank_header_missing' using errcode='23514';
    end if;
    return;
  end if;
  if v_head.status='published' then
    select array_agg(id order by position,id) into v_ids from app.aveli_conduct_questions where version=p_version;
    if v_ids is null or v_head.question_ids is distinct from v_ids or v_head.bank_hash is distinct from app.aveli_bank_hash_v1(p_version)
      or exists(select 1 from app.aveli_conduct_questions where version=p_version and (status<>'published' or approved_at is null)) then
      raise exception 'aveli_bank_seal_invalid' using errcode='23514';
    end if;
    foreach v_q in array v_ids loop perform app.assessment_assert_question_pair(v_q,true); end loop;
  elsif exists(select 1 from app.aveli_conduct_questions where version=p_version and status='published') then
    raise exception 'aveli_bank_seal_missing' using errcode='23514';
  end if;
end $$;
create function app.assessment_aveli_seal_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_version integer;
begin
  if tg_table_name='aveli_conduct_bank_versions' then
    perform app.assessment_assert_aveli_seal(coalesce(new.version,old.version));
  else
    if tg_table_name='aveli_conduct_questions' then
      if tg_op<>'INSERT' then perform app.assessment_assert_aveli_seal(old.version); end if;
      if tg_op<>'DELETE' then perform app.assessment_assert_aveli_seal(new.version); end if;
    else
      for v_version in select distinct version from app.aveli_conduct_questions
        where id in (case when tg_op<>'INSERT' then old.question_id end,case when tg_op<>'DELETE' then new.question_id end) loop
        perform app.assessment_assert_aveli_seal(v_version);
      end loop;
    end if;
  end if;
  return null;
end $$;

create function app.assessment_question_write_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_qids uuid[]:='{}';v_owners uuid[]:='{}';v_versions integer[]:='{}';v_id uuid;v_version integer;v_a record;
  v_enforced boolean:=app.assessment_protocol_is_enforced();
begin
  if not v_enforced and tg_table_name not like 'aveli_%'
    and not exists(select 1 from app.assessment_review_heads where state in ('requested','approved','published')) then
    return coalesce(new,old);
  end if;
  if v_enforced and coalesce(current_setting('app.assessment_protocol',true),'')<>'1' then
    raise exception 'assessment_protocol_required' using errcode='23514';
  end if;
  if tg_table_name like 'aveli_%' then
    perform id from app.aveli_conduct_bank_owner where id=1 for update;
    if tg_table_name='aveli_conduct_questions' then
      if tg_op<>'INSERT' then v_versions:=array_append(v_versions,old.version); end if;
      if tg_op<>'DELETE' then v_versions:=array_append(v_versions,new.version); end if;
    else
      if tg_op<>'INSERT' then v_qids:=array_append(v_qids,old.question_id); end if;
      if tg_op<>'DELETE' then v_qids:=array_append(v_qids,new.question_id); end if;
      select array_agg(distinct version order by version) into v_versions from app.aveli_conduct_questions where id=any(v_qids);
    end if;
    for v_version in select distinct x from unnest(v_versions) x order by x loop
      perform version from app.aveli_conduct_bank_versions where version=v_version for update;
      if not found and v_enforced then raise exception 'aveli_bank_header_missing' using errcode='23514'; end if;
      if exists(select 1 from app.aveli_conduct_bank_versions where version=v_version and status='published') then
        raise exception 'aveli_bank_immutable' using errcode='23514';
      end if;
    end loop;
  else
    if tg_table_name='assessment_questions' then
      if tg_op<>'INSERT' then v_owners:=array_append(v_owners,old.version_id); end if;
      if tg_op<>'DELETE' then v_owners:=array_append(v_owners,new.version_id); end if;
    else
      if tg_op<>'INSERT' then v_qids:=array_append(v_qids,old.question_id); end if;
      if tg_op<>'DELETE' then v_qids:=array_append(v_qids,new.question_id); end if;
      select array_agg(distinct version_id order by version_id) into v_owners from app.assessment_questions where id=any(v_qids);
    end if;
    for v_id in select distinct a.course_family_id from app.assessment_versions v join app.assessments a on a.id=v.assessment_id
      where v.id=any(v_owners) order by a.course_family_id loop perform app.assessment_lock_family(v_id); end loop;
    for v_a in select v.id,a.id as assessment_id,v.published_at from app.assessment_versions v
      join app.assessments a on a.id=v.assessment_id where v.id=any(v_owners) order by a.id,v.id loop
      perform id from app.assessments where id=v_a.assessment_id for update;
      perform id from app.assessment_versions where id=v_a.id for update;
      if v_a.published_at is not null then raise exception 'assessment_bank_immutable' using errcode='23514'; end if;
      if exists(select 1 from app.assessment_review_heads where assessment_version_id=v_a.id and state in ('requested','approved','published')) then
        raise exception 'assessment_review_locked' using errcode='23514';
      end if;
    end loop;
  end if;
  return coalesce(new,old);
end $$;

create function app.assessment_attempt_evidence_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_attempt app.assessment_attempts;v_family uuid;v_scope text;v_other record;
begin
  select a.*,p.course_family_id,p.scope::text into v_other from app.assessment_attempts a
    join app.assessment_versions v on v.id=a.version_id join app.assessments p on p.id=v.assessment_id
    where a.id=new.attempt_id;
  if not found or v_other.scope<>'family' then raise exception 'assessment_family_attempt_required' using errcode='23514'; end if;
  perform app.assessment_lock_family(v_other.course_family_id);
  perform id from app.assessment_attempts where id=new.attempt_id for update;
  if tg_table_name='assessment_diploma_attempt_states' then
    if tg_op='UPDATE' and (to_jsonb(new)-'is_open') is distinct from (to_jsonb(old)-'is_open') then
      raise exception 'assessment_attempt_state_identity_immutable' using errcode='23514';
    end if;
    if new.user_id<>v_other.user_id or new.course_family_id<>v_other.course_family_id
      or new.is_open is distinct from (v_other.submitted_at is null and not exists(select 1 from app.assessment_attempt_closures where attempt_id=new.attempt_id)) then
      raise exception 'assessment_attempt_state_invalid' using errcode='23514';
    end if;
  elsif tg_table_name='assessment_attempt_closures' then
    if v_other.submitted_at is not null or exists(select 1 from app.assessment_attempt_closures where attempt_id=new.attempt_id) then
      raise exception 'assessment_attempt_already_terminal' using errcode='23514';
    end if;
    if new.reason='voluntary_cancel' and new.actor_user_id<>v_other.user_id then
      raise exception 'assessment_attempt_actor_invalid' using errcode='23514';
    end if;
    if new.reason='version_retired' and new.retirement_version_id<>v_other.version_id then
      raise exception 'assessment_attempt_retirement_invalid' using errcode='23514';
    end if;
    if new.reason='legacy_parallel' and (app.assessment_protocol_is_enforced() or exists(
      select 1 from app.assessment_diploma_attempt_states where attempt_id=new.attempt_id and registration_kind='new')) then
      raise exception 'assessment_legacy_closure_outside_transition' using errcode='23514';
    end if;
    if new.reason='legacy_parallel' and new.retained_attempt_id is not null and (
      new.retained_attempt_id=new.attempt_id or not exists(select 1 from app.assessment_attempts x
      join app.assessment_versions v on v.id=x.version_id join app.assessments a on a.id=v.assessment_id
      where x.id=new.retained_attempt_id and x.user_id=v_other.user_id and a.course_family_id=v_other.course_family_id
        and a.scope='family' and x.submitted_at is null
        and not exists(select 1 from app.assessment_version_retirements r where r.version_id=x.version_id)
        and not exists(select 1 from app.assessment_attempt_closures c where c.attempt_id=x.id))) then
      raise exception 'assessment_attempt_retained_invalid' using errcode='23514';
    end if;
    new.closed_at:=clock_timestamp();new.recorded_at:=new.closed_at;
  elsif tg_table_name='assessment_conduct_acceptances' then
    if new.accepted_at is distinct from v_other.conduct_accepted_at then
      raise exception 'assessment_conduct_time_invalid' using errcode='23514';
    end if;
  elsif tg_table_name='assessment_attempt_commands' then
    if new.user_id<>v_other.user_id then raise exception 'assessment_command_owner_invalid' using errcode='23514'; end if;
    if new.resolution='cancelled' and not exists(select 1 from app.assessment_attempt_closures
      where attempt_id=new.attempt_id and reason='voluntary_cancel') then
      raise exception 'assessment_command_resolution_invalid' using errcode='23514';
    end if;
    if new.resolution='already_terminal' and v_other.submitted_at is null and not exists(
      select 1 from app.assessment_attempt_closures where attempt_id=new.attempt_id) then
      raise exception 'assessment_command_resolution_invalid' using errcode='23514';
    end if;
  end if;
  return new;
end $$;

create function app.assessment_assert_answers_v1(p_served uuid[],p_answers jsonb) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare v_answer record;v_question record;v_index jsonb;v_seen integer[];v_i integer;
begin
  if jsonb_typeof(p_answers) is distinct from 'object' then raise exception 'answers_invalid' using errcode='23514'; end if;
  for v_answer in select * from jsonb_each(p_answers) loop
    if not exists(select 1 from unnest(p_served) id where id::text=v_answer.key)
      or jsonb_typeof(v_answer.value) is distinct from 'array' then raise exception 'answers_invalid' using errcode='23514'; end if;
    select kind,options into v_question from (
      select kind,options from app.assessment_questions where id=v_answer.key::uuid
      union all select kind,options from app.aveli_conduct_questions where id=v_answer.key::uuid) q;
    if not found or (v_question.kind in ('single','boolean') and jsonb_array_length(v_answer.value)>1) then
      raise exception 'answers_invalid' using errcode='23514';
    end if;
    v_seen:='{}';
    for v_index in select value from jsonb_array_elements(v_answer.value) loop
      if jsonb_typeof(v_index)<>'number' or v_index::text !~ '^[0-9]+$' or length(v_index::text)>9 then
        raise exception 'answers_invalid' using errcode='23514';
      end if;
      v_i:=(v_index::text)::integer;
      if v_i>=jsonb_array_length(v_question.options) or v_i=any(v_seen) then raise exception 'answers_invalid' using errcode='23514'; end if;
      v_seen:=array_append(v_seen,v_i);
    end loop;
  end loop;
end $$;
create function app.assessment_attempt_base_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_a record;v_q uuid;v_aveli_version integer;v_aveli_ids uuid[];v_teacher_count integer;
begin
  if not app.assessment_protocol_is_enforced() then return new; end if;
  select a.* into v_a from app.assessment_versions v join app.assessments a on a.id=v.assessment_id where v.id=new.version_id;
  if v_a.scope<>'family' then return new; end if;
  if coalesce(current_setting('app.assessment_protocol',true),'')<>'1' then
    raise exception 'assessment_protocol_required' using errcode='23514';
  end if;
  perform app.assessment_lock_family(v_a.course_family_id);
  perform id from app.assessments where id=v_a.id for update;
  if tg_op='INSERT' then
    if new.submitted_at is not null or new.answers<>'{}'::jsonb then
      raise exception 'assessment_attempt_starts_open' using errcode='23514';
    end if;
  else
    if (to_jsonb(new)-array['submitted_at','answers','correct_count','passed','grading_source'])
      is distinct from (to_jsonb(old)-array['submitted_at','answers','correct_count','passed','grading_source'])
      or old.submitted_at is not null or new.submitted_at is null then
      raise exception 'assessment_attempt_identity_or_unsaved_answers' using errcode='23514';
    end if;
    if exists(select 1 from app.assessment_attempt_closures where attempt_id=new.id) then
      raise exception 'assessment_attempt_already_terminal' using errcode='23514';
    end if;
  end if;
  if exists(select 1 from app.assessment_version_retirements where version_id=new.version_id) then
    raise exception 'assessment_version_retired' using errcode='23514';
  end if;
  if not exists(select 1 from app.assessment_versions where id=new.version_id and published_at is not null)
    or (select count(distinct x) from unnest(new.served_question_ids) x)<>cardinality(new.served_question_ids) then
    raise exception 'assessment_integrity_invalid' using errcode='23514';
  end if;
  foreach v_q in array new.served_question_ids loop
    if exists(select 1 from app.assessment_questions where id=v_q and version_id=new.version_id) then
      perform app.assessment_assert_question_pair(v_q,false,false);
    elsif exists(select 1 from app.aveli_conduct_questions q join app.aveli_conduct_bank_versions h on h.version=q.version
      where q.id=v_q and h.status='published' and v_q=any(h.question_ids)) then
      perform app.assessment_assert_question_pair(v_q,true);
    else raise exception 'assessment_integrity_invalid' using errcode='23514'; end if;
  end loop;
  select count(*) into v_teacher_count from app.assessment_questions where id=any(new.served_question_ids) and version_id=new.version_id;
  if tg_op='INSERT' and v_teacher_count<>v_a.served_question_count then raise exception 'assessment_integrity_invalid' using errcode='23514'; end if;
  select min(version),array_agg(id order by position,id) into v_aveli_version,v_aveli_ids
    from app.aveli_conduct_questions where id=any(new.served_question_ids);
  if v_aveli_version is null or (select count(distinct version) from app.aveli_conduct_questions where id=any(new.served_question_ids))<>1
    or v_aveli_ids is distinct from (select question_ids from app.aveli_conduct_bank_versions where version=v_aveli_version and status='published') then
    raise exception 'assessment_integrity_invalid' using errcode='23514';
  end if;
  if tg_op='UPDATE' then perform app.assessment_assert_answers_v1(new.served_question_ids,new.answers); end if;
  return new;
end $$;
create function app.assessment_attempt_projection_close() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid;
begin
  if tg_table_name='assessment_attempt_closures' then v_id:=new.attempt_id;
  elsif new.submitted_at is not null then v_id:=new.id;
  else return null; end if;
  update app.assessment_diploma_attempt_states set is_open=false where attempt_id=v_id and is_open;
  return null;
end $$;
create function app.assessment_assert_attempt_binding(p_attempt_id uuid,p_require_new boolean default false) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare v_a record;v_state app.assessment_diploma_attempt_states;
begin
  select x.*,a.scope::text,a.course_family_id into v_a from app.assessment_attempts x
    join app.assessment_versions v on v.id=x.version_id join app.assessments a on a.id=v.assessment_id where x.id=p_attempt_id;
  if not found or v_a.scope<>'family' then return; end if;
  select * into v_state from app.assessment_diploma_attempt_states where attempt_id=p_attempt_id;
  if not found or v_state.user_id<>v_a.user_id or v_state.course_family_id<>v_a.course_family_id
    or v_state.is_open is distinct from (v_a.submitted_at is null and not exists(select 1 from app.assessment_attempt_closures where attempt_id=p_attempt_id)) then
    raise exception 'assessment_attempt_state_missing_or_invalid' using errcode='23514';
  end if;
  if v_a.submitted_at is not null and exists(select 1 from app.assessment_attempt_closures where attempt_id=p_attempt_id) then
    raise exception 'assessment_attempt_multiple_terminals' using errcode='23514';
  end if;
  if not exists(select 1 from app.assessment_conduct_acceptances where attempt_id=p_attempt_id and accepted_at=v_a.conduct_accepted_at) then
    raise exception 'assessment_conduct_evidence_missing' using errcode='23514';
  end if;
  if p_require_new and not exists(select 1 from app.assessment_attempt_commands where attempt_id=p_attempt_id and action='start' and resolution='started') then
    raise exception 'assessment_start_command_missing' using errcode='23514';
  end if;
  if p_require_new and v_state.registration_kind<>'new' then
    raise exception 'assessment_attempt_registration_invalid' using errcode='23514';
  end if;
end $$;
create function app.assessment_attempt_binding_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid;
begin
  if tg_table_name='assessment_attempts' then
    if not app.assessment_protocol_is_enforced() then return null; end if;
    perform app.assessment_assert_attempt_binding(new.id,tg_op='INSERT');
  else
    v_id:=new.attempt_id;
    perform app.assessment_assert_attempt_binding(v_id,false);
  end if;
  return null;
end $$;
create function app.assessment_retirement_closures_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if app.assessment_protocol_is_enforced() and exists(select 1 from app.assessment_attempts x
    join app.assessment_versions v on v.id=x.version_id join app.assessments a on a.id=v.assessment_id
    where x.version_id=new.version_id and a.scope='family' and x.submitted_at is null
      and not exists(select 1 from app.assessment_attempt_closures c where c.attempt_id=x.id)) then
    raise exception 'assessment_retirement_closures_missing' using errcode='23514';
  end if;
  return null;
end $$;

create function app.assessment_review_snapshot_v1(p_version_id uuid) returns jsonb
language sql stable set search_path=pg_catalog,app set timezone='UTC' as $$
  select jsonb_build_object(
    'format','diploma-review-jsonb-v1',
    'assessment',jsonb_build_object('id',a.id,'course_family_id',a.course_family_id,'scope',a.scope,
      'course_id',a.course_id,'lesson_id',a.lesson_id,'title',a.title,'served_question_count',a.served_question_count),
    'version',jsonb_build_object('id',v.id,'version',v.version),
    'teacher_id',f.teacher_id,
    'definition',case when d.course_family_id is null then null else jsonb_build_object('title',d.title,
      'examiner_user_id',d.examiner_user_id,'examiner_signature_name',d.examiner_signature_name,
      'family_assessment_id',d.family_assessment_id,'quality_assurance_confirmed_by',d.quality_assurance_confirmed_by,
      'quality_assurance_confirmed_at',d.quality_assurance_confirmed_at) end,
    'questions',coalesce((select jsonb_agg(jsonb_build_object('id',q.id,'position',q.position,'kind',q.kind,
      'prompt',q.prompt,'options',q.options,'explanation',q.explanation,'source_block_ref',q.source_block_ref,
      'authored_by_authority',q.authored_by_authority,'correct',k.correct,'approved_by',q.approved_by,
      'approved_at',q.approved_at) order by q.position,q.id)
      from app.assessment_questions q left join app.assessment_answer_keys k on k.question_id=q.id where q.version_id=v.id),'[]'::jsonb),
    'courses',coalesce((select jsonb_agg(jsonb_build_object('id',c.id,'title',c.title,'position',c.group_position)
      order by c.group_position,c.id) from app.courses c where c.course_group_id=a.course_family_id
      and c.visibility='public' and c.required_enrollment_source='purchase'),'[]'::jsonb),
    'lessons',coalesce((select jsonb_agg(jsonb_build_object('id',l.id,'course_id',l.course_id,
      'title',l.lesson_title,'position',l.position,'source_hash',app.assessment_jsonb_sha256(jsonb_build_object(
      'content_document',lc.content_document,'content_markdown',lc.content_markdown))) order by c.group_position,l.position,l.id)
      from app.courses c join app.lessons l on l.course_id=c.id left join app.lesson_contents lc on lc.lesson_id=l.id
      where c.course_group_id=a.course_family_id and c.visibility='public' and c.required_enrollment_source='purchase'
        and not l.retired),'[]'::jsonb),
    'comparisons',coalesce((select jsonb_agg(jsonb_build_object('assessment_id',sa.id,'version_id',sv.id,
      'version',sv.version,'published',sv.published_at is not null,'retired',exists(select 1 from app.assessment_version_retirements r where r.version_id=sv.id),
      'questions',coalesce((select jsonb_agg(jsonb_build_object('id',sq.id,'position',sq.position,'prompt',sq.prompt,
        'source_block_ref',sq.source_block_ref) order by sq.position,sq.id) from app.assessment_questions sq where sq.version_id=sv.id),'[]'::jsonb))
      order by sa.id,sv.version,sv.id)
      from app.assessments sa join app.assessment_versions sv on sv.assessment_id=sa.id
      where sa.course_family_id=a.course_family_id and sa.scope in ('lesson','course')
        and (sv.published_at is null or sv.version=(select max(x.version) from app.assessment_versions x
          where x.assessment_id=sa.id and x.published_at is not null))),'[]'::jsonb)
  ) from app.assessment_versions v join app.assessments a on a.id=v.assessment_id
    join app.course_families f on f.id=a.course_family_id left join app.credential_definitions d on d.course_family_id=a.course_family_id
    where v.id=p_version_id and a.scope='family'
$$;

create function app.assessment_review_submission_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_a record;v_snapshot jsonb;v_q uuid;
begin
  select a.*,v.published_at,f.teacher_id into v_a from app.assessment_versions v
    join app.assessments a on a.id=v.assessment_id join app.course_families f on f.id=a.course_family_id where v.id=new.original_version_id;
  if not found or v_a.id<>new.original_assessment_id or v_a.scope<>'family' or v_a.published_at is not null
    or v_a.teacher_id<>new.submitted_by then raise exception 'assessment_review_source_invalid' using errcode='23514'; end if;
  perform app.assessment_lock_family(v_a.course_family_id);
  perform id from app.assessments where id=v_a.id for update;
  if exists(select 1 from app.assessment_review_heads where assessment_version_id=new.original_version_id and state in ('requested','approved','published')) then
    raise exception 'assessment_review_locked' using errcode='23514';
  end if;
  for v_q in select id from app.assessment_questions where version_id=new.original_version_id loop
    perform app.assessment_assert_question_pair(v_q,false);
  end loop;
  if not exists(select 1 from app.assessment_questions where version_id=new.original_version_id)
    or exists(select 1 from app.assessment_questions where version_id=new.original_version_id and approved_at is null) then
    raise exception 'assessment_review_bank_incomplete' using errcode='23514';
  end if;
  v_snapshot:=app.assessment_review_snapshot_v1(new.original_version_id);
  if v_snapshot is null or new.snapshot is distinct from v_snapshot or new.revision_hash is distinct from app.assessment_jsonb_sha256(v_snapshot) then
    raise exception 'assessment_review_snapshot_invalid' using errcode='23514';
  end if;
  return new;
end $$;

create function app.assessment_review_event_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_s app.assessment_review_submissions;v_prev app.assessment_review_events;v_head app.assessment_review_heads;
  v_role text;v_actor_active boolean;v_count integer;v_distinct integer;v_qid uuid;v_teacher uuid;v_family uuid;
begin
  select * into strict v_s from app.assessment_review_submissions where id=new.submission_id;
  v_family:=(v_s.snapshot #>> '{assessment,course_family_id}')::uuid;
  v_teacher:=(v_s.snapshot->>'teacher_id')::uuid;
  perform app.assessment_lock_family(v_family);
  perform id from app.assessments where id=v_s.original_assessment_id for update;
  if new.actor_user_id is not null then
    select role::text,deletion_state='active' into v_role,v_actor_active from app.auth_subjects where user_id=new.actor_user_id;
    if v_actor_active is distinct from true then raise exception 'assessment_review_actor_inactive' using errcode='23514'; end if;
  end if;
  select * into v_head from app.assessment_review_heads where assessment_version_id=v_s.original_version_id;
  if new.event_type='requested' then
    if new.actor_user_id<>v_s.submitted_by or (v_head.state in ('requested','approved','published')) then
      raise exception 'assessment_review_transition_invalid' using errcode='23514';
    end if;
  else
    select * into v_prev from app.assessment_review_events where id=new.previous_event_id;
    if not found or v_prev.submission_id<>new.submission_id or v_head.last_event_id is distinct from new.previous_event_id
      or v_head.submission_id<>new.submission_id
      or v_prev.event_type not in ('requested','approved')
      or (new.event_type='approved' and v_prev.event_type<>'requested')
      or (new.event_type='published' and v_prev.event_type<>'approved') then
      raise exception 'assessment_review_transition_invalid' using errcode='23514';
    end if;
  end if;
  if new.event_type in ('requested','withdrawn','published') and new.actor_user_id is distinct from v_teacher then
    raise exception 'assessment_review_teacher_invalid' using errcode='23514';
  end if;
  if new.event_type in ('approved','returned') and (v_role is distinct from 'admin' or new.source_ref is null or btrim(new.source_ref)='') then
    raise exception 'assessment_review_actor_binding_missing' using errcode='23514';
  end if;
  if new.event_type in ('requested','approved','published') and
    v_s.snapshot is distinct from app.assessment_review_snapshot_v1(v_s.original_version_id) then
    raise exception 'assessment_review_changed' using errcode='23514';
  end if;
  if new.event_type='approved' then
    v_count:=jsonb_array_length(v_s.snapshot->'questions');
    select count(distinct x) into v_distinct from unnest(new.reviewed_question_ids) x;
    if new.reviewed_question_ids is null or cardinality(new.reviewed_question_ids)<(v_count+4)/5
      or v_distinct<>cardinality(new.reviewed_question_ids) or array_position(new.reviewed_question_ids,null) is not null then
      raise exception 'assessment_second_reading_missing' using errcode='23514';
    end if;
    foreach v_qid in array new.reviewed_question_ids loop
      if not exists(select 1 from jsonb_array_elements(v_s.snapshot->'questions') q where q->>'id'=v_qid::text) then
        raise exception 'assessment_second_reading_missing' using errcode='23514';
      end if;
    end loop;
  end if;
  return new;
end $$;
create function app.assessment_review_head_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if tg_op='DELETE' then
    if exists(select 1 from app.assessment_versions where id=old.assessment_version_id) then
      raise exception 'assessment_review_live_head_required' using errcode='23514';
    end if;
    return old;
  end if;
  if tg_op='UPDATE' and new.assessment_version_id<>old.assessment_version_id then
    raise exception 'assessment_review_head_identity_immutable' using errcode='23514';
  end if;
  if not exists(select 1 from app.assessment_review_submissions s join app.assessment_review_events e on e.submission_id=s.id
    where s.id=new.submission_id and s.original_version_id=new.assessment_version_id
      and e.id=new.last_event_id and e.event_type=new.state) then
    raise exception 'assessment_review_head_invalid' using errcode='23514';
  end if;
  return new;
end $$;
create function app.assessment_assert_review_binding(p_submission_id uuid) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare v_s app.assessment_review_submissions;v_e app.assessment_review_events;v_head app.assessment_review_heads;
begin
  select * into strict v_s from app.assessment_review_submissions where id=p_submission_id;
  select e.* into v_e from app.assessment_review_events e where e.submission_id=p_submission_id
    and not exists(select 1 from app.assessment_review_events n where n.previous_event_id=e.id);
  if not found then raise exception 'assessment_review_event_missing' using errcode='23514'; end if;
  select * into v_head from app.assessment_review_heads where assessment_version_id=v_s.original_version_id;
  if v_e.event_type in ('requested','approved','published') and (v_head.submission_id is distinct from p_submission_id
    or v_head.last_event_id is distinct from v_e.id or v_head.state is distinct from v_e.event_type) then
    raise exception 'assessment_review_head_invalid' using errcode='23514';
  end if;
  if v_head.submission_id=p_submission_id and (v_head.last_event_id<>v_e.id or v_head.state<>v_e.event_type) then
    raise exception 'assessment_review_head_invalid' using errcode='23514';
  end if;
  if v_e.event_type in ('requested','approved') and v_s.snapshot is distinct from app.assessment_review_snapshot_v1(v_s.original_version_id) then
    raise exception 'assessment_review_invalidation_missing' using errcode='23514';
  end if;
  if v_e.event_type='published' and not exists(select 1 from app.assessment_versions where id=v_s.original_version_id and published_at is not null) then
    raise exception 'assessment_review_publication_missing' using errcode='23514';
  end if;
  if v_e.event_type in ('withdrawn','returned','invalidated') and exists(select 1 from app.assessment_versions
    where id=v_s.original_version_id and published_at is null and operator_approved_at is not null) then
    raise exception 'assessment_review_old_approval_remains' using errcode='23514';
  end if;
end $$;
create function app.assessment_review_binding_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if tg_table_name='assessment_review_submissions' then perform app.assessment_assert_review_binding(new.id);
  else perform app.assessment_assert_review_binding(new.submission_id); end if;
  return null;
end $$;

create function app.assessment_assert_publication(p_version_id uuid) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare v_a record;v_q uuid;v_n integer;v_steps integer;v_step record;v_min integer;v_have integer;v_pos integer:=0;
begin
  select a.*,v.published_at,v.lesson_ids into v_a from app.assessment_versions v join app.assessments a on a.id=v.assessment_id where v.id=p_version_id;
  if not found or v_a.published_at is null then return; end if;
  select count(*) into v_n from app.assessment_questions where version_id=p_version_id;
  v_min:=case when v_a.scope='family' then 3*v_a.served_question_count else 25 end;
  if v_n<v_min or exists(select 1 from app.assessment_questions where version_id=p_version_id and approved_at is null) then
    raise exception 'assessment_publication_bank_incomplete' using errcode='23514';
  end if;
  for v_q in select id from app.assessment_questions where version_id=p_version_id loop perform app.assessment_assert_question_pair(v_q,false); end loop;
  if v_a.scope='family' then
    if v_a.served_question_count not between 20 and 25 then raise exception 'assessment_draw_invalid' using errcode='23514'; end if;
    select count(*) into v_steps from app.courses where course_group_id=v_a.course_family_id and visibility='public' and required_enrollment_source='purchase';
    if v_steps<2 then raise exception 'family_not_diploma_eligible' using errcode='23514'; end if;
    for v_step in select id from app.courses where course_group_id=v_a.course_family_id and visibility='public'
      and required_enrollment_source='purchase' order by group_position,id loop
      v_pos:=v_pos+1;
      select count(*) into v_have from app.assessment_questions q join app.lessons l
        on l.id=(q.source_block_ref->>'lesson_id')::uuid where q.version_id=p_version_id and l.course_id=v_step.id and not l.retired;
      if v_have < (v_min/v_steps + case when v_pos=v_steps then v_min%v_steps else 0 end) then
        raise exception 'assessment_step_quota_missing' using errcode='23514';
      end if;
    end loop;
    if not exists(select 1 from app.assessment_review_heads where assessment_version_id=p_version_id and state='published') then
      raise exception 'assessment_review_publication_missing' using errcode='23514';
    end if;
  elsif v_a.served_question_count<>5 then
    raise exception 'assessment_draw_invalid' using errcode='23514';
  end if;
end $$;
create function app.assessment_publication_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if app.assessment_protocol_is_enforced() and new.published_at is not null then perform app.assessment_assert_publication(new.id); end if;
  return null;
end $$;

create function app.assessment_source_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_old jsonb:=case when tg_op<>'INSERT' then to_jsonb(old) end;
  v_new jsonb:=case when tg_op<>'DELETE' then to_jsonb(new) end;
  v_families uuid[]:='{}';v_id uuid;v_a record;v_version uuid;
begin
  if not app.assessment_protocol_is_enforced() then return coalesce(new,old); end if;
  if tg_table_name='course_families' then
    if tg_op<>'INSERT' then v_families:=array_append(v_families,old.id); end if;
  elsif tg_table_name='courses' then
    if tg_op='UPDATE' and (v_old->'title',v_old->'course_group_id',v_old->'group_position',v_old->'visibility',v_old->'required_enrollment_source')
      is not distinct from (v_new->'title',v_new->'course_group_id',v_new->'group_position',v_new->'visibility',v_new->'required_enrollment_source') then
      return new;
    end if;
    if tg_op<>'INSERT' then v_families:=array_append(v_families,old.course_group_id); end if;
    if tg_op<>'DELETE' then v_families:=array_append(v_families,new.course_group_id); end if;
  elsif tg_table_name='lessons' then
    select array_agg(distinct course_group_id order by course_group_id) into v_families from app.courses
      where id in ((v_old->>'course_id')::uuid,(v_new->>'course_id')::uuid);
  elsif tg_table_name='lesson_contents' then
    select array_agg(distinct c.course_group_id order by c.course_group_id) into v_families from app.lessons l
      join app.courses c on c.id=l.course_id where l.id in ((v_old->>'lesson_id')::uuid,(v_new->>'lesson_id')::uuid);
  elsif tg_table_name='credential_definitions' then
    if tg_op='UPDATE' and (v_old->'title',v_old->'examiner_user_id',v_old->'examiner_signature_name',v_old->'family_assessment_id',
      v_old->'quality_assurance_confirmed_by',v_old->'quality_assurance_confirmed_at') is not distinct from
      (v_new->'title',v_new->'examiner_user_id',v_new->'examiner_signature_name',v_new->'family_assessment_id',
      v_new->'quality_assurance_confirmed_by',v_new->'quality_assurance_confirmed_at') then return new; end if;
    if tg_op<>'INSERT' then v_families:=array_append(v_families,old.course_family_id); end if;
    if tg_op<>'DELETE' then v_families:=array_append(v_families,new.course_family_id); end if;
  elsif tg_table_name='assessments' then
    if tg_op='UPDATE' and new.served_question_count<>old.served_question_count and exists(
      select 1 from app.assessment_versions where assessment_id=old.id
        and (published_at is not null or operator_approved_at is not null)) then
      raise exception 'assessment_draw_locked' using errcode='23514';
    end if;
    if tg_op='UPDATE' and (v_old->'scope',v_old->'course_family_id',v_old->'course_id',v_old->'lesson_id')
      is distinct from (v_new->'scope',v_new->'course_family_id',v_new->'course_id',v_new->'lesson_id')
      and exists(select 1 from app.assessment_versions where assessment_id=old.id and published_at is not null) then
      raise exception 'assessment_published_placement_immutable' using errcode='23514';
    end if;
    if tg_op<>'INSERT' then v_families:=array_append(v_families,old.course_family_id); end if;
    if tg_op<>'DELETE' then v_families:=array_append(v_families,new.course_family_id); end if;
  else
    if tg_table_name='assessment_versions' then
      select array_agg(distinct course_family_id order by course_family_id) into v_families from app.assessments
        where id in ((v_old->>'assessment_id')::uuid,(v_new->>'assessment_id')::uuid);
    else
      select array_agg(distinct a.course_family_id order by a.course_family_id) into v_families from app.assessment_versions v
        join app.assessments a on a.id=v.assessment_id where v.id=(v_new->>'version_id')::uuid;
    end if;
  end if;
  if coalesce(current_setting('app.assessment_protocol',true),'')<>'1' then
    raise exception 'assessment_protocol_required' using errcode='23514';
  end if;
  for v_id in select distinct x from unnest(v_families) x where x is not null order by x loop
    perform app.assessment_lock_family(v_id);
    if tg_table_name in ('assessments','credential_definitions') and exists(
      select 1 from app.assessment_review_heads h join app.assessment_versions v on v.id=h.assessment_version_id
      join app.assessments a on a.id=v.assessment_id where a.course_family_id=v_id and h.state in ('requested','approved')
        and (tg_table_name<>'assessments' or a.id=coalesce((v_new->>'id')::uuid,(v_old->>'id')::uuid))) then
      raise exception 'assessment_review_locked' using errcode='23514';
    end if;
  end loop;
  if tg_table_name='courses' and tg_op='UPDATE' and v_new->'course_group_id' is distinct from v_old->'course_group_id' and exists(
    select 1 from app.assessments a where a.course_id=(v_old->>'id')::uuid
      or a.lesson_id in(select id from app.lessons where course_id=(v_old->>'id')::uuid)
      or (a.scope='family' and (exists(select 1 from app.assessment_versions v join app.assessment_questions q on q.version_id=v.id
        where v.assessment_id=a.id and q.source_block_ref->>'lesson_id' in(select id::text from app.lessons where course_id=(v_old->>'id')::uuid))
      or exists(select 1 from app.assessment_versions v where v.assessment_id=a.id and v.published_at is not null
        and v.lesson_ids && array(select id from app.lessons where course_id=(v_old->>'id')::uuid))))) then
    raise exception 'assessment_course_move_dependency' using errcode='23514';
  end if;
  if tg_table_name='assessment_versions' and tg_op='DELETE' and exists(select 1 from app.assessment_review_heads
    where assessment_version_id=(v_old->>'id')::uuid and state in ('requested','approved','published')) then
    raise exception 'assessment_review_locked' using errcode='23514';
  end if;
  return coalesce(new,old);
end $$;
create function app.assessment_sources_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_submission uuid;
begin
  for v_submission in select submission_id from app.assessment_review_heads where state in ('requested','approved') loop
    perform app.assessment_assert_review_binding(v_submission);
  end loop;
  return null;
end $$;

create function app.assessment_family_guard_deferred() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid;
begin
  v_id:=case when tg_table_name='course_families' then (to_jsonb(new)->>'id')::uuid else (to_jsonb(old)->>'family_id')::uuid end;
  if app.assessment_protocol_is_enforced() and exists(select 1 from app.course_families where id=v_id)
    and not exists(select 1 from app.assessment_family_protocols where family_id=v_id) then
    raise exception 'assessment_family_protocol_missing' using errcode='23514';
  end if;
  return null;
end $$;
create function app.assessment_control_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid;v_version integer;v_bank record;
begin
  if tg_op='DELETE' or old.enforced_at is not null or new.id<>old.id or new.protocol_version<>old.protocol_version
    or new.enforced_at is null then raise exception 'assessment_protocol_monotonic' using errcode='23514'; end if;
  if not exists(select 1 from app.auth_subjects where user_id=new.activated_by and role='admin' and deletion_state='active') then
    raise exception 'assessment_activation_actor_invalid' using errcode='23514';
  end if;
  if exists(select 1 from app.course_families f where not exists(select 1 from app.assessment_family_protocols p where p.family_id=f.id)) then
    raise exception 'assessment_family_protocol_missing' using errcode='23514';
  end if;
  for v_id in select q.id from app.assessment_questions q join app.assessment_versions v on v.id=q.version_id
    where v.published_at is null loop perform app.assessment_assert_question_pair(v_id,false,true); end loop;
  for v_id in select q.id from app.assessment_questions q join app.assessment_versions v on v.id=q.version_id
    where v.published_at is not null loop perform app.assessment_assert_question_pair(v_id,false,false); end loop;
  for v_bank in select v.id,a.scope,a.served_question_count from app.assessment_versions v
    join app.assessments a on a.id=v.assessment_id where v.published_at is not null loop
    if (select count(*) from app.assessment_questions where version_id=v_bank.id)
       < (case when v_bank.scope='family' then 3*v_bank.served_question_count else 25 end)
      or exists(select 1 from app.assessment_questions where version_id=v_bank.id and approved_at is null) then
      raise exception 'assessment_published_bank_invalid' using errcode='23514';
    end if;
  end loop;
  for v_id in select id from app.aveli_conduct_questions loop perform app.assessment_assert_question_pair(v_id,true); end loop;
  if exists(select 1 from app.aveli_conduct_questions q where not exists(select 1 from app.aveli_conduct_bank_versions h where h.version=q.version)) then
    raise exception 'aveli_bank_header_missing' using errcode='23514';
  end if;
  for v_version in select version from app.aveli_conduct_bank_versions loop perform app.assessment_assert_aveli_seal(v_version); end loop;
  for v_id in select x.id from app.assessment_attempts x join app.assessment_versions v on v.id=x.version_id
    join app.assessments a on a.id=v.assessment_id where a.scope='family' and x.submitted_at is null loop
    perform app.assessment_assert_attempt_binding(v_id,false);
  end loop;
  if exists(select 1 from app.assessment_diploma_attempt_states s join app.assessment_attempts x on x.id=s.attempt_id
    join app.assessment_version_retirements r on r.version_id=x.version_id where s.is_open) then
    raise exception 'assessment_retired_attempt_open' using errcode='23514';
  end if;
  return new;
end $$;

do $$ declare v_table text; begin
  foreach v_table in array array['assessments','assessment_versions','assessment_version_retirements',
    'assessment_questions','assessment_answer_keys','assessment_attempts','aveli_conduct_questions','aveli_conduct_answer_keys',
    'course_families','courses','lessons','lesson_contents','credential_definitions',
    'assessment_family_protocols','assessment_diploma_attempt_states','assessment_attempt_closures','assessment_attempt_commands',
    'assessment_conduct_acceptances','aveli_conduct_bank_versions','assessment_review_submissions','assessment_review_events','assessment_review_heads'] loop
    execute format('create trigger aa_asmt_protocol_barrier before insert or update or delete on app.%I for each statement execute function app.assessment_protocol_barrier()',v_table);
  end loop;
  foreach v_table in array array['assessment_attempt_closures','assessment_attempt_commands','assessment_conduct_acceptances',
    'assessment_review_submissions','assessment_review_events','aveli_conduct_bank_owner'] loop
    execute format('create trigger aa_asmt_append_only before update or delete on app.%I for each row execute function app.assessment_evidence_append_only()',v_table);
  end loop;
  foreach v_table in array array['assessment_questions','assessment_answer_keys','aveli_conduct_questions','aveli_conduct_answer_keys'] loop
    execute format('create trigger aa_asmt_question_write before insert or update or delete on app.%I for each row execute function app.assessment_question_write_guard()',v_table);
    execute format('create constraint trigger aa_asmt_question_pair after insert or update or delete on app.%I deferrable initially deferred for each row execute function app.assessment_question_pair_deferred()',v_table);
  end loop;
  foreach v_table in array array['assessment_diploma_attempt_states','assessment_attempt_closures','assessment_attempt_commands','assessment_conduct_acceptances'] loop
    execute format('create trigger aa_asmt_attempt_evidence before insert on app.%I for each row execute function app.assessment_attempt_evidence_guard()',v_table);
    execute format('create constraint trigger aa_asmt_attempt_binding after insert or update on app.%I deferrable initially deferred for each row execute function app.assessment_attempt_binding_deferred()',v_table);
  end loop;
  foreach v_table in array array['course_families','courses','lessons','lesson_contents','credential_definitions',
    'assessments','assessment_versions','assessment_version_retirements'] loop
    execute format('create trigger aa_asmt_source_guard before insert or update or delete on app.%I for each row execute function app.assessment_source_guard()',v_table);
    execute format('create constraint trigger aa_asmt_source_revision after insert or update or delete on app.%I deferrable initially deferred for each row execute function app.assessment_sources_deferred()',v_table);
  end loop;
  foreach v_table in array array['assessment_questions','assessment_answer_keys'] loop
    execute format('create constraint trigger aa_asmt_source_revision after insert or update or delete on app.%I deferrable initially deferred for each row execute function app.assessment_sources_deferred()',v_table);
  end loop;
  foreach v_table in array array['assessment_review_submissions','assessment_review_events','assessment_review_heads'] loop
    execute format('create constraint trigger aa_asmt_review_binding after insert or update on app.%I deferrable initially deferred for each row execute function app.assessment_review_binding_deferred()',v_table);
  end loop;
end $$;
create trigger aa_asmt_control_monotonic before update or delete on app.assessment_attempt_protocol_control for each row execute function app.assessment_control_guard();
create trigger aa_asmt_family_identity before update on app.assessment_family_protocols for each row execute function app.assessment_evidence_append_only();
create trigger aa_asmt_state_no_delete before delete on app.assessment_diploma_attempt_states for each row execute function app.assessment_evidence_append_only();
create trigger aa_asmt_state_update before update on app.assessment_diploma_attempt_states for each row execute function app.assessment_attempt_evidence_guard();
create trigger aa_asmt_attempt_base before insert or update on app.assessment_attempts for each row execute function app.assessment_attempt_base_guard();
create trigger aa_asmt_attempt_close after update on app.assessment_attempts for each row execute function app.assessment_attempt_projection_close();
create trigger aa_asmt_closure_close after insert on app.assessment_attempt_closures for each row execute function app.assessment_attempt_projection_close();
create constraint trigger aa_asmt_attempt_binding after insert or update on app.assessment_attempts deferrable initially deferred for each row execute function app.assessment_attempt_binding_deferred();
create constraint trigger aa_asmt_retirement_closures after insert on app.assessment_version_retirements deferrable initially deferred for each row execute function app.assessment_retirement_closures_deferred();
create trigger aa_asmt_aveli_seal before insert or update or delete on app.aveli_conduct_bank_versions for each row execute function app.assessment_aveli_seal_guard();
create constraint trigger aa_asmt_aveli_seal_bound after insert or update or delete on app.aveli_conduct_bank_versions deferrable initially deferred for each row execute function app.assessment_aveli_seal_deferred();
create constraint trigger aa_asmt_aveli_seal_bound after insert or update or delete on app.aveli_conduct_questions deferrable initially deferred for each row execute function app.assessment_aveli_seal_deferred();
create constraint trigger aa_asmt_aveli_seal_bound after insert or update or delete on app.aveli_conduct_answer_keys deferrable initially deferred for each row execute function app.assessment_aveli_seal_deferred();
create trigger aa_asmt_review_submission before insert on app.assessment_review_submissions for each row execute function app.assessment_review_submission_guard();
create trigger aa_asmt_review_event before insert on app.assessment_review_events for each row execute function app.assessment_review_event_guard();
create trigger aa_asmt_review_head before insert or update or delete on app.assessment_review_heads for each row execute function app.assessment_review_head_guard();
create constraint trigger aa_asmt_publication after insert or update on app.assessment_versions deferrable initially deferred for each row execute function app.assessment_publication_deferred();
create constraint trigger aa_asmt_family_guard after insert on app.course_families deferrable initially deferred for each row execute function app.assessment_family_guard_deferred();
create constraint trigger aa_asmt_family_guard after delete on app.assessment_family_protocols deferrable initially deferred for each row execute function app.assessment_family_guard_deferred();

do $$ declare v_table text; v_function regprocedure; begin
  foreach v_table in array array['assessment_attempt_protocol_control','assessment_family_protocols','assessment_diploma_attempt_states',
    'assessment_attempt_closures','assessment_attempt_commands','assessment_conduct_acceptances','aveli_conduct_bank_owner',
    'aveli_conduct_bank_versions','assessment_review_submissions','assessment_review_events','assessment_review_heads'] loop
    execute format('alter table app.%I enable row level security',v_table);
    execute format('revoke all on table app.%I from public,anon,authenticated',v_table);
  end loop;
  for v_function in select p.oid::regprocedure from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    where n.nspname='app' and p.proname in (
      'assessment_protocol_is_enforced','assessment_lock_protocol','assessment_lock_family','assessment_protocol_barrier',
      'assessment_evidence_append_only','assessment_jsonb_sha256','assessment_assert_question_structure','assessment_assert_question_pair',
      'assessment_question_pair_deferred','aveli_bank_hash_v1','assessment_aveli_seal_guard','assessment_assert_aveli_seal',
      'assessment_aveli_seal_deferred','assessment_question_write_guard','assessment_attempt_evidence_guard',
      'assessment_assert_answers_v1','assessment_attempt_base_guard','assessment_attempt_projection_close','assessment_assert_attempt_binding',
      'assessment_attempt_binding_deferred','assessment_retirement_closures_deferred','assessment_review_snapshot_v1',
      'assessment_review_submission_guard','assessment_review_event_guard','assessment_review_head_guard',
      'assessment_assert_review_binding','assessment_review_binding_deferred','assessment_assert_publication','assessment_publication_deferred',
      'assessment_source_guard','assessment_sources_deferred','assessment_family_guard_deferred','assessment_control_guard') loop
    execute format('revoke all on function %s from public,anon,authenticated',v_function);
  end loop;
end $$;

create table app.course_achievement_protocol_control (
  id smallint primary key check (id = 1),
  protocol_version integer not null check (protocol_version = 1),
  enforced_at timestamptz,
  activation_ref text,
  activation_digest text,
  activated_by uuid references app.auth_subjects(user_id),
  constraint course_achievement_protocol_activation_shape check (
    (enforced_at is null and activation_ref is null and activation_digest is null and activated_by is null)
    or (enforced_at is not null and nullif(btrim(activation_ref),'') is not null
        and activation_digest is not null and activation_digest ~ '^[0-9a-f]{64}$' and activated_by is not null)
  )
);
insert into app.course_achievement_protocol_control(id,protocol_version) values (1,1);

create table app.course_achievement_input_events (
  id bigint generated always as identity primary key,
  mutation_id uuid not null unique,
  source_xid bigint not null unique,
  format_version integer not null default 1 check (format_version = 1),
  kind text not null check (kind in ('mutation','bootstrap','verified_historical')),
  effective_at timestamptz not null,
  recorded_at timestamptz not null default clock_timestamp(),
  family_ids uuid[] not null,
  course_ids uuid[] not null,
  subject_ids uuid[] not null,
  source_changes jsonb not null check (jsonb_typeof(source_changes) = 'array' and jsonb_array_length(source_changes)>0),
  snapshot_ids uuid[] not null,
  source_ref text,
  historical_proof jsonb,
  evidence_sha256 text not null check (evidence_sha256 ~ '^[0-9a-f]{64}$'),
  constraint course_achievement_input_dates check (effective_at <= recorded_at),
  constraint course_achievement_input_bootstrap_ref check (kind <> 'bootstrap' or nullif(btrim(source_ref),'') is not null),
  constraint course_achievement_input_arrays check (
    array_position(family_ids,null) is null and array_position(course_ids,null) is null
    and array_position(subject_ids,null) is null and array_position(snapshot_ids,null) is null)
);
create index course_achievement_input_families_idx on app.course_achievement_input_events using gin(family_ids);
create index course_achievement_input_subjects_idx on app.course_achievement_input_events using gin(subject_ids);

create table app.course_achievement_requirement_snapshots (
  id uuid primary key,
  input_event_id bigint not null references app.course_achievement_input_events(id),
  course_id uuid not null,
  course_family_id uuid not null,
  course_title text not null check (btrim(course_title) <> ''),
  family_name text not null check (btrim(family_name) <> ''),
  course_exists boolean not null,
  is_public boolean not null,
  is_premium boolean not null,
  applicable boolean not null,
  family_version_id uuid,
  resolver_version integer not null default 1 check (resolver_version=1),
  lessons jsonb not null check (jsonb_typeof(lessons)='array'),
  subtests jsonb not null check (jsonb_typeof(subtests)='array'),
  evidence_sha256 text not null check(evidence_sha256 ~ '^[0-9a-f]{64}$'),
  unique(course_id,input_event_id),
  constraint course_achievement_snapshot_applicable check (
    not applicable or (course_exists and is_public and is_premium and family_version_id is not null and jsonb_array_length(lessons)>0))
);
create index course_achievement_snapshot_course_order_idx on app.course_achievement_requirement_snapshots(course_id,input_event_id desc);
create index course_achievement_snapshot_family_idx on app.course_achievement_requirement_snapshots(course_family_id,input_event_id);

create table app.course_achievement_work (
  id uuid primary key default gen_random_uuid(),
  mutation_id uuid not null unique default gen_random_uuid(),
  source_xid bigint not null unique default txid_current(),
  input_event_id bigint unique references app.course_achievement_input_events(id),
  state text not null default 'building' check (state in ('building','pending','leased','complete','review_required')),
  family_ids uuid[] not null default '{}',
  course_ids uuid[] not null default '{}',
  subject_ids uuid[] not null default '{}',
  source_changes jsonb not null default '[]' check (jsonb_typeof(source_changes)='array'),
  deleted_contexts jsonb not null default '[]' check (jsonb_typeof(deleted_contexts)='array'),
  bootstrap_ref text,
  import_manifest jsonb,
  historical_item jsonb,
  lease_token uuid,
  lease_until timestamptz,
  attempts integer not null default 0 check(attempts>=0),
  last_error_code text,
  completed_at timestamptz,
  recorded_at timestamptz not null default clock_timestamp(),
  constraint course_achievement_work_state_shape check (
    (state='building' and input_event_id is null)
    or (state<>'building' and input_event_id is not null)),
  constraint course_achievement_work_lease_shape check (
    (state='leased' and lease_token is not null and lease_until is not null)
    or (state<>'leased' and lease_token is null and lease_until is null)),
  constraint course_achievement_work_completion_shape check (
    (state in ('complete','review_required')) = (completed_at is not null))
);
create index course_achievement_work_pending_idx on app.course_achievement_work(state,input_event_id) where state in ('pending','leased');

create table app.course_achievements (
  id uuid primary key default gen_random_uuid(),
  subject_user_id uuid not null references app.auth_subjects(user_id),
  requirement_snapshot_id uuid not null references app.course_achievement_requirement_snapshots(id),
  qualifying_input_event_id bigint not null references app.course_achievement_input_events(id),
  root_achievement_id uuid not null,
  previous_revision_id uuid references app.course_achievements(id),
  achieved_at timestamptz not null,
  recorded_at timestamptz not null default clock_timestamp(),
  date_basis text not null check (date_basis in ('observed_qualification','verified_historical','bootstrap_control')),
  date_evidence_ref text,
  completion_evidence jsonb not null check(jsonb_typeof(completion_evidence)='array'),
  pass_evidence jsonb not null check(jsonb_typeof(pass_evidence)='array'),
  enrollment_evidence jsonb not null check(jsonb_typeof(enrollment_evidence)='object'),
  qualification_sha256 text not null check(qualification_sha256 ~ '^[0-9a-f]{64}$'),
  evidence_sha256 text not null check(evidence_sha256 ~ '^[0-9a-f]{64}$'),
  idempotency_key text not null unique check(btrim(idempotency_key)<>''),
  constraint course_achievement_root_fk foreign key(root_achievement_id) references app.course_achievements(id) deferrable initially deferred,
  constraint course_achievement_dates check(achieved_at <= recorded_at),
  constraint course_achievement_revision_shape check ((id=root_achievement_id)=(previous_revision_id is null)),
  constraint course_achievement_verified_date_ref check (date_basis<>'verified_historical' or nullif(btrim(date_evidence_ref),'') is not null)
);
create unique index course_achievement_independent_evidence_idx on app.course_achievements(subject_user_id,qualification_sha256) where previous_revision_id is null;
create unique index course_achievement_revision_successor_idx on app.course_achievements(previous_revision_id) where previous_revision_id is not null;
create index course_achievement_snapshot_idx on app.course_achievements(requirement_snapshot_id);
create index course_achievement_event_idx on app.course_achievements(qualifying_input_event_id);
create index course_achievement_root_idx on app.course_achievements(root_achievement_id);

create table app.course_achievement_review_approvals (
  id uuid primary key default gen_random_uuid(),
  target_achievement_id uuid not null references app.course_achievements(id),
  root_achievement_id uuid not null references app.course_achievements(id),
  previous_correction_event_id uuid,
  approved_by uuid not null references app.auth_subjects(user_id),
  bound_person_subject_id uuid not null references app.auth_subjects(user_id),
  person_binding_revision text not null check(btrim(person_binding_revision)<>''),
  decision_ref text not null check(btrim(decision_ref)<>''),
  reason_code text not null check(reason_code ~ '^[a-z][a-z0-9_]{0,79}$'),
  reviewed_evidence_sha256 text not null check(reviewed_evidence_sha256 ~ '^[0-9a-f]{64}$'),
  outcome text not null check(outcome in ('invalidate','replace')),
  replacement_evidence_sha256 text,
  approved_at timestamptz not null default clock_timestamp(),
  check(approved_by=bound_person_subject_id),
  check((outcome='invalidate' and replacement_evidence_sha256 is null)
    or (outcome='replace' and replacement_evidence_sha256 is not null and replacement_evidence_sha256 ~ '^[0-9a-f]{64}$'))
);
create index course_achievement_approval_target_idx on app.course_achievement_review_approvals(target_achievement_id);
create index course_achievement_approval_root_idx on app.course_achievement_review_approvals(root_achievement_id);
create index course_achievement_approval_actor_idx on app.course_achievement_review_approvals(approved_by);
create index course_achievement_approval_person_idx on app.course_achievement_review_approvals(bound_person_subject_id);

create table app.course_achievement_correction_events (
  id uuid primary key default gen_random_uuid(),
  approval_id uuid not null unique references app.course_achievement_review_approvals(id),
  target_achievement_id uuid not null references app.course_achievements(id),
  root_achievement_id uuid not null references app.course_achievements(id),
  previous_correction_event_id uuid unique references app.course_achievement_correction_events(id),
  replacement_achievement_id uuid unique references app.course_achievements(id),
  outcome text not null check(outcome in ('invalidate','replace')),
  executed_by uuid not null references app.auth_subjects(user_id),
  command_id uuid not null,
  recorded_at timestamptz not null default clock_timestamp(),
  unique(executed_by,command_id),
  check((outcome='invalidate' and replacement_achievement_id is null)
    or (outcome='replace' and replacement_achievement_id is not null))
);
create unique index course_achievement_correction_first_idx on app.course_achievement_correction_events(root_achievement_id) where previous_correction_event_id is null;
create index course_achievement_correction_target_idx on app.course_achievement_correction_events(target_achievement_id);
create index course_achievement_correction_root_idx on app.course_achievement_correction_events(root_achievement_id);
alter table app.course_achievement_review_approvals add constraint course_achievement_approval_previous_fk
  foreign key(previous_correction_event_id) references app.course_achievement_correction_events(id);
create index course_achievement_approval_previous_idx on app.course_achievement_review_approvals(previous_correction_event_id);

create table app.credential_conduct_acceptance_bindings (
  credential_id uuid primary key references app.credentials(id),
  attempt_id uuid not null unique references app.assessment_conduct_acceptances(attempt_id),
  recorded_at timestamptz not null default clock_timestamp(),
  evidence_sha256 text not null check(evidence_sha256 ~ '^[0-9a-f]{64}$')
);

create function app.course_achievement_uuid_object(p_value jsonb,p_keys text[]) returns boolean
language plpgsql immutable set search_path=pg_catalog,app set timezone='UTC' as $$
declare k text;
begin
  if jsonb_typeof(p_value) is distinct from 'object'
    or (select array_agg(x order by x) from jsonb_object_keys(p_value)x) is distinct from p_keys then return false; end if;
  foreach k in array p_keys loop
    if jsonb_typeof(p_value->k) is distinct from 'string' or (p_value->>k)::uuid is null then return false; end if;
  end loop;
  return true;
end; $$;

create function app.course_achievement_context_shape(p_value jsonb) returns boolean
language plpgsql immutable set search_path=pg_catalog,app set timezone='UTC' as $$
declare k text; member jsonb;
begin
  if jsonb_typeof(p_value) is distinct from 'object'
    or (select array_agg(x order by x) from jsonb_object_keys(p_value)x) is distinct from
      array['applicable','course_exists','course_family_id','course_id','course_title','family_name','family_version_id','is_premium','is_public','lessons','resolver_version','subtests']::text[] then return false; end if;
  foreach k in array array['course_id','course_family_id'] loop
    if jsonb_typeof(p_value->k) is distinct from 'string' or (p_value->>k)::uuid is null then return false; end if;
  end loop;
  foreach k in array array['course_title','family_name'] loop
    if jsonb_typeof(p_value->k) is distinct from 'string' or nullif(btrim(p_value->>k),'') is null then return false; end if;
  end loop;
  foreach k in array array['applicable','course_exists','is_premium','is_public'] loop
    if jsonb_typeof(p_value->k) is distinct from 'boolean' then return false; end if;
  end loop;
  if p_value->'resolver_version' is distinct from '1'::jsonb or jsonb_typeof(p_value->'lessons') is distinct from 'array'
    or jsonb_typeof(p_value->'subtests') is distinct from 'array' then return false; end if;
  if p_value->'family_version_id' <> 'null'::jsonb
    and (jsonb_typeof(p_value->'family_version_id') is distinct from 'string' or (p_value->>'family_version_id')::uuid is null) then return false; end if;
  for member in select value from jsonb_array_elements(p_value->'lessons') loop
    if not app.course_achievement_uuid_object(member,array['course_id','lesson_id'])
      or member->>'course_id' is distinct from p_value->>'course_id' then return false; end if;
  end loop;
  if jsonb_array_length(p_value->'lessons')<>(select count(distinct x->>'lesson_id') from jsonb_array_elements(p_value->'lessons')x) then return false; end if;
  for member in select value from jsonb_array_elements(p_value->'subtests') loop
    if jsonb_typeof(member) is distinct from 'object' or (select array_agg(x order by x) from jsonb_object_keys(member)x)
      is distinct from array['assessment_id','course_id','lesson_id','scope','version_id']::text[] then return false; end if;
    if not app.course_achievement_uuid_object(member-array['lesson_id','scope'],array['assessment_id','course_id','version_id'])
      or member->>'course_id' is distinct from p_value->>'course_id' or jsonb_typeof(member->'scope') is distinct from 'string'
      or member->>'scope' not in ('course','lesson') then return false; end if;
    if member->>'scope'='course' and member->'lesson_id' is distinct from 'null'::jsonb then return false; end if;
    if member->>'scope'='lesson' and (jsonb_typeof(member->'lesson_id') is distinct from 'string' or (member->>'lesson_id')::uuid is null) then return false; end if;
  end loop;
  if jsonb_array_length(p_value->'subtests')<>(select count(distinct x->>'assessment_id') from jsonb_array_elements(p_value->'subtests')x) then return false; end if;
  if (p_value->>'applicable')::boolean and (p_value->>'course_exists'<>'true' or p_value->>'is_public'<>'true'
    or p_value->>'is_premium'<>'true' or p_value->'family_version_id'='null'::jsonb or jsonb_array_length(p_value->'lessons')=0) then return false; end if;
  return true;
end; $$;

create function app.course_achievement_verified_import_facts(p_manifest jsonb,p_item jsonb) returns jsonb
language plpgsql stable set search_path=pg_catalog,app set timezone='UTC' as $$
declare control app.course_achievement_protocol_control%rowtype; ctx jsonb; x jsonb; facts jsonb:='[]'; row_data record;
  subject_id uuid; course_id uuid; achieved timestamptz; expected_lessons jsonb; expected_tests jsonb; enrollment_context jsonb;
begin
  select * into control from app.course_achievement_protocol_control where id=1;
  if control.enforced_at is null or p_manifest is null or p_item is null or p_manifest->>'format' is distinct from 'dipl-course-history-v1'
    or jsonb_typeof(p_manifest->'historical_imports') is distinct from 'array'
    or encode(sha256(convert_to(p_manifest::text,'UTF8')),'hex')<>control.activation_digest
    or not exists(select 1 from jsonb_array_elements(p_manifest->'historical_imports') i where i=p_item) then
    raise exception 'historical import is not an exact member of the bound activation manifest';
  end if;
  if (select array_agg(k order by k) from jsonb_object_keys(p_item-'enrollment_context')k) <> array['achieved_at','completion_evidence','course_id','enrollment_evidence','import_id','pass_evidence','requirement_context','source_ref','subject_user_id']::text[]
    or nullif(btrim(p_item->>'source_ref'),'') is null then raise exception 'historical import item shape invalid'; end if;
  subject_id:=(p_item->>'subject_user_id')::uuid; course_id:=(p_item->>'course_id')::uuid; achieved:=(p_item->>'achieved_at')::timestamptz;
  ctx:=p_item->'requirement_context';
  if not app.course_achievement_context_shape(ctx) then raise exception 'historical context typed shape invalid'; end if;
  if subject_id is null or course_id is null or achieved is null or achieved>control.enforced_at
    or jsonb_typeof(ctx)<>'object' or ctx->>'course_id' is distinct from course_id::text or (ctx->>'resolver_version')::int is distinct from 1
    or ctx->>'course_exists' is distinct from 'true' or ctx->>'is_public' is distinct from 'true' or ctx->>'is_premium' is distinct from 'true' or ctx->>'applicable' is distinct from 'true'
    or (ctx->>'family_version_id')::uuid is null or nullif(btrim(ctx->>'course_title'),'') is null
    or nullif(btrim(ctx->>'family_name'),'') is null or (ctx->>'course_family_id')::uuid is null
    or jsonb_typeof(ctx->'lessons')<>'array' or jsonb_array_length(ctx->'lessons')=0 or jsonb_typeof(ctx->'subtests')<>'array'
    or jsonb_typeof(p_item->'completion_evidence')<>'array' or jsonb_typeof(p_item->'pass_evidence')<>'array'
    or jsonb_typeof(p_item->'enrollment_evidence')<>'object' then raise exception 'historical import context invalid'; end if;
  if (select array_agg(k order by k) from jsonb_object_keys(ctx)k) <>
    array['applicable','course_exists','course_family_id','course_id','course_title','family_name','family_version_id','is_premium','is_public','lessons','resolver_version','subtests']::text[] then
    raise exception 'historical import context has unadmitted fields';
  end if;
  if exists(select 1 from app.auth_subjects where user_id=subject_id and tombstoned_at is not null and achieved>=tombstoned_at)
    or exists(select 1 from app.course_achievement_input_events e cross join lateral jsonb_array_elements(e.source_changes)f
      where f->>'kind'='subject_closed' and f->>'user_id'=subject_id::text and e.effective_at<=achieved) then
    raise exception 'historical qualification is not before subject closure';
  end if;
  if not exists(select 1 from app.assessment_versions av join app.assessments a on a.id=av.assessment_id
      where av.id=(ctx->>'family_version_id')::uuid and av.published_at is not null and av.published_at<=achieved
        and a.scope::text='family' and a.course_family_id=(ctx->>'course_family_id')::uuid
        and not exists(select 1 from jsonb_array_elements(ctx->'lessons')l where not ((l->>'lesson_id')::uuid=any(av.lesson_ids)))) then
    raise exception 'historical family version/lesson membership is unproved';
  end if;
  for x in select value from jsonb_array_elements(p_item->'completion_evidence') loop
    if not app.course_achievement_uuid_object(x,array['course_id','lesson_id','source_id']) then raise exception 'historical completion shape invalid'; end if;
    select lc.id,lc.user_id,lc.course_id,lc.lesson_id,lc.completed_at into row_data from app.lesson_completions lc where lc.id=(x->>'source_id')::uuid;
    if not found or row_data.user_id<>subject_id or row_data.course_id<>course_id or row_data.lesson_id<>(x->>'lesson_id')::uuid
      or row_data.course_id<>(x->>'course_id')::uuid or row_data.completed_at>achieved then raise exception 'historical completion source unproved'; end if;
    facts:=facts||jsonb_build_array(jsonb_build_object('kind','completion_available','source_id',row_data.id,'user_id',subject_id,
      'course_id',row_data.course_id,'lesson_id',row_data.lesson_id,'source_at',row_data.completed_at));
  end loop;
  select coalesce(jsonb_agg(jsonb_build_object('lesson_id',el->'lesson_id','course_id',el->'course_id') order by el->>'lesson_id'),'[]') into expected_lessons
    from jsonb_array_elements(p_item->'completion_evidence')el;
  if expected_lessons<>(select jsonb_agg(el order by el->>'lesson_id') from jsonb_array_elements(ctx->'lessons')el)
    or jsonb_array_length(expected_lessons)<>(select count(distinct el->>'lesson_id') from jsonb_array_elements(expected_lessons)el) then
    raise exception 'historical completion set differs from exact requirement set';
  end if;
  if jsonb_array_length(ctx->'subtests')<>(select count(distinct el->>'assessment_id') from jsonb_array_elements(ctx->'subtests')el) then
    raise exception 'historical subtest membership duplicated';
  end if;
  for x in select value from jsonb_array_elements(ctx->'subtests') loop
    if not exists(select 1 from app.assessments a join app.assessment_versions av on av.assessment_id=a.id
      where a.id=(x->>'assessment_id')::uuid and av.id=(x->>'version_id')::uuid and av.published_at<=achieved
        and a.course_id=(p_item->>'course_id')::uuid and a.scope::text=x->>'scope'
        and a.lesson_id is not distinct from (x->>'lesson_id')::uuid and a.scope::text in ('course','lesson')) then
      raise exception 'historical required placement/version unproved';
    end if;
  end loop;
  for x in select value from jsonb_array_elements(p_item->'pass_evidence') loop
    if not app.course_achievement_uuid_object(x,array['assessment_id','source_id','version_id']) then raise exception 'historical pass shape invalid'; end if;
    select aa.id,aa.user_id,aa.version_id,aa.submitted_at,a.id assessment_id,a.course_id,a.scope into row_data
      from app.assessment_attempts aa join app.assessment_versions av on av.id=aa.version_id join app.assessments a on a.id=av.assessment_id
      where aa.id=(x->>'source_id')::uuid and aa.passed is true and aa.submitted_at is not null;
    if not found or row_data.user_id<>subject_id or row_data.course_id<>course_id or row_data.scope::text not in ('course','lesson')
      or row_data.assessment_id<>(x->>'assessment_id')::uuid or row_data.version_id<>(x->>'version_id')::uuid or row_data.submitted_at>achieved then
      raise exception 'historical passing source unproved';
    end if;
    facts:=facts||jsonb_build_array(jsonb_build_object('kind','subtest_pass_available','source_id',row_data.id,'user_id',subject_id,
      'course_id',row_data.course_id,'assessment_id',row_data.assessment_id,'version_id',row_data.version_id,'source_at',row_data.submitted_at));
  end loop;
  if (select coalesce(jsonb_agg(el->'assessment_id' order by el->>'assessment_id'),'[]') from jsonb_array_elements(p_item->'pass_evidence')el)
    <>(select coalesce(jsonb_agg(el->'assessment_id' order by el->>'assessment_id'),'[]') from jsonb_array_elements(ctx->'subtests')el) then
    raise exception 'historical passing set differs from exact requirement set';
  end if;
  x:=p_item->'enrollment_evidence';
  if not app.course_achievement_uuid_object(x,array['course_id','source_id']) then raise exception 'historical enrollment shape invalid'; end if;
  select ce.id,ce.user_id,ce.course_id,ce.granted_at into row_data from app.course_enrollments ce where ce.id=(x->>'source_id')::uuid;
  if not found or row_data.user_id<>subject_id or row_data.course_id<>(x->>'course_id')::uuid or row_data.granted_at>achieved then raise exception 'historical enrollment source unproved'; end if;
  enrollment_context:=case when row_data.course_id=course_id then ctx else p_item->'enrollment_context' end;
  if not app.course_achievement_context_shape(enrollment_context) or enrollment_context->>'course_id' is distinct from row_data.course_id::text
    or enrollment_context->>'course_family_id' is distinct from ctx->>'course_family_id'
    or enrollment_context->>'is_premium' is distinct from 'true' or enrollment_context->>'course_exists' is distinct from 'true'
    or (enrollment_context->>'resolver_version')::int is distinct from 1
    or nullif(btrim(enrollment_context->>'course_title'),'') is null or nullif(btrim(enrollment_context->>'family_name'),'') is null
    or (select array_agg(k order by k) from jsonb_object_keys(enrollment_context)k)<>
      array['applicable','course_exists','course_family_id','course_id','course_title','family_name','family_version_id','is_premium','is_public','lessons','resolver_version','subtests']::text[] then
    raise exception 'historical premium enrollment family context unproved';
  end if;
  facts:=facts||jsonb_build_array(jsonb_build_object('kind','enrollment_added','source_id',row_data.id,'user_id',subject_id,'course_id',row_data.course_id));
  return facts;
end; $$;

create function app.import_verified_course_achievement_history(p_manifest jsonb,p_import_id uuid) returns uuid
language plpgsql security definer set search_path=pg_catalog,app set timezone='UTC' as $$
declare item jsonb; existing uuid; control app.course_achievement_protocol_control%rowtype;
begin
  if not app.course_achievement_lock_protocol() then raise exception 'historical import requires activated CRED protocol'; end if;
  select value into item from jsonb_array_elements(p_manifest->'historical_imports') where value->>'import_id'=p_import_id::text;
  if item is null or (select count(*) from jsonb_array_elements(p_manifest->'historical_imports') where value->>'import_id'=p_import_id::text)<>1 then
    raise exception 'historical import identity must occur exactly once';
  end if;
  perform 1 from app.auth_subjects where user_id=(item->>'subject_user_id')::uuid for share;
  if not found then raise exception 'historical import subject missing'; end if;
  perform pg_advisory_xact_lock(hashtextextended('course-achievement-import:'||p_import_id::text,0));
  select * into control from app.course_achievement_protocol_control where id=1;
  if p_manifest->>'format' is distinct from 'dipl-course-history-v1'
    or encode(sha256(convert_to(p_manifest::text,'UTF8')),'hex') is distinct from control.activation_digest then
    raise exception 'historical import is not an exact member of the bound activation manifest';
  end if;
  select mutation_id into existing from app.course_achievement_input_events where mutation_id=p_import_id
    and kind='verified_historical' and historical_proof->>'activation_digest'=control.activation_digest
    and source_ref=item->>'source_ref';
  if found then return existing; end if;
  perform app.course_achievement_verified_import_facts(p_manifest,item);
  insert into app.course_achievement_work(mutation_id,subject_ids,course_ids,family_ids,import_manifest,historical_item)
    values(p_import_id,array[(item->>'subject_user_id')::uuid],
      (select array_agg(distinct x order by x) from unnest(array[(item->>'course_id')::uuid,(item->'enrollment_evidence'->>'course_id')::uuid])x),
      array[(item->'requirement_context'->>'course_family_id')::uuid],p_manifest,item);
  return p_import_id;
end; $$;

create function app.course_achievement_lock_protocol() returns boolean
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare v_active boolean;
begin
  perform app.assessment_lock_protocol();
  select enforced_at is not null into v_active from app.course_achievement_protocol_control where id=1 for share;
  if not found then raise exception 'course achievement protocol control missing'; end if;
  return v_active;
end; $$;

create function app.course_achievement_protocol_barrier() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
begin perform app.course_achievement_lock_protocol(); return null; end; $$;

create function app.course_achievement_immutable() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
begin raise exception '% is immutable historical evidence',tg_table_name; end; $$;

create function app.course_achievement_control_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
begin
  if tg_op='DELETE' or old.enforced_at is not null or new.enforced_at is null
    or new.id<>old.id or new.protocol_version<>old.protocol_version then
    raise exception 'course achievement control permits one activation only';
  end if;
  if not app.assessment_protocol_is_enforced() then raise exception 'activate ASMT before CRED'; end if;
  perform 1 from app.auth_subjects where user_id=new.activated_by and role::text='admin' and deletion_state::text='active' for share;
  if not found then raise exception 'course achievement activation requires active admin'; end if;
  if exists(select 1 from app.course_achievement_work where state='building') then
    raise exception 'course achievement activation has unsealed work';
  end if;
  return new;
end; $$;
create trigger course_achievement_control_monotone before update or delete on app.course_achievement_protocol_control
  for each row execute function app.course_achievement_control_guard();

create function app.course_achievement_context(p_course_id uuid) returns jsonb
language plpgsql stable set search_path=pg_catalog,app set timezone='UTC' as $$
declare c record; v record; v_lessons jsonb; v_subtests jsonb; v_applicable boolean;
begin
  select x.id,x.title,x.course_group_id,x.visibility::text visibility,x.required_enrollment_source::text source,f.name family_name
    into c from app.courses x join app.course_families f on f.id=x.course_group_id where x.id=p_course_id;
  if not found then return null; end if;
  select av.id,av.lesson_ids,ar.version_id retired into v
    from app.assessments a join lateral (
      select vv.* from app.assessment_versions vv where vv.assessment_id=a.id and vv.published_at is not null
        order by vv.version desc,vv.id desc limit 1
    ) av on true left join app.assessment_version_retirements ar on ar.version_id=av.id
    where a.course_family_id=c.course_group_id and a.scope::text='family' and a.status::text<>'retired';
  select coalesce(jsonb_agg(jsonb_build_object('lesson_id',l.id,'course_id',l.course_id) order by l.id),'[]')
    into v_lessons from app.lessons l where l.course_id=c.id and l.id=any(coalesce(v.lesson_ids,'{}'::uuid[]));
  select coalesce(jsonb_agg(jsonb_build_object('assessment_id',a.id,'version_id',vv.id,'course_id',a.course_id,
      'lesson_id',a.lesson_id,'scope',a.scope::text) order by a.id),'[]') into v_subtests
    from app.assessments a join lateral (
      select av.id from app.assessment_versions av where av.assessment_id=a.id and av.published_at is not null
      order by av.version desc,av.id desc limit 1
    ) vv on true where a.course_id=c.id and a.scope::text in ('course','lesson') and a.status::text<>'retired'
      and not exists(select 1 from app.assessment_version_retirements r where r.version_id=vv.id);
  v_applicable := c.visibility='public' and c.source='purchase' and v.id is not null and v.retired is null
    and jsonb_array_length(v_lessons)>0;
  return jsonb_build_object('course_id',c.id,'course_family_id',c.course_group_id,'course_title',c.title,
    'family_name',c.family_name,'course_exists',true,'is_public',c.visibility='public','is_premium',c.source='purchase',
    'applicable',v_applicable,'family_version_id',v.id,'resolver_version',1,'lessons',v_lessons,'subtests',v_subtests);
end; $$;

create function app.prepare_course_achievement_mutation(
  p_subject_ids uuid[],p_course_ids uuid[],p_family_ids uuid[],p_bootstrap_ref text default null
) returns uuid
language plpgsql security definer set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; v_subjects uuid[]; v_courses uuid[]; v_families uuid[]; f uuid;
begin
  if not app.course_achievement_lock_protocol() and p_bootstrap_ref is null then return null; end if;
  select coalesce(array_agg(distinct x order by x),'{}') into v_subjects from unnest(coalesce(p_subject_ids,'{}')) x where x is not null;
  select coalesce(array_agg(distinct x order by x),'{}') into v_courses from unnest(coalesce(p_course_ids,'{}')) x where x is not null;
  select coalesce(array_agg(distinct x order by x),'{}') into v_families from (
    select unnest(coalesce(p_family_ids,'{}')) x union select course_group_id from app.courses where id=any(v_courses)
  ) s where x is not null;
  select * into w from app.course_achievement_work where source_xid=txid_current();
  if found then
    if w.state<>'building' then raise exception 'course achievement mutation already sealed'; end if;
    if not w.subject_ids@>v_subjects or not w.course_ids@>v_courses or not w.family_ids@>v_families then
      raise exception 'prepare complete course achievement scope before source writes; restart for expansion';
    end if;
    return w.mutation_id;
  end if;
  perform 1 from app.auth_subjects where user_id=any(v_subjects) order by user_id for update;
  if (select count(*) from app.auth_subjects where user_id=any(v_subjects))<>cardinality(v_subjects) then
    raise exception 'course achievement subject missing';
  end if;
  perform 1 from app.courses where id=any(v_courses) order by id for update;
  select coalesce(array_agg(distinct x order by x),'{}') into v_families from (
    select unnest(coalesce(p_family_ids,'{}')) x union select course_group_id from app.courses where id=any(v_courses)
  ) s where x is not null;
  foreach f in array v_families loop
    if exists(select 1 from app.course_families where id=f) then perform app.assessment_lock_family(f); end if;
  end loop;
  if w.id is null then
    insert into app.course_achievement_work(subject_ids,course_ids,family_ids,bootstrap_ref)
      values(v_subjects,v_courses,v_families,p_bootstrap_ref) returning * into w;
  else
    update app.course_achievement_work set subject_ids=(select coalesce(array_agg(distinct x order by x),'{}') from unnest(w.subject_ids||v_subjects)x),
      course_ids=(select coalesce(array_agg(distinct x order by x),'{}') from unnest(w.course_ids||v_courses)x),
      family_ids=(select coalesce(array_agg(distinct x order by x),'{}') from unnest(w.family_ids||v_families)x)
      where id=w.id returning * into w;
  end if;
  return w.mutation_id;
end; $$;

create function app.course_achievement_work_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
begin
  if tg_op='INSERT' then
    if new.import_manifest is not null or new.historical_item is not null then
      perform app.course_achievement_verified_import_facts(new.import_manifest,new.historical_item);
      if new.mutation_id<>(new.historical_item->>'import_id')::uuid then raise exception 'historical mutation identity mismatch'; end if;
    end if;
    if new.source_xid<>txid_current() or new.state<>'building' or new.source_changes<>'[]'::jsonb
      or new.deleted_contexts<>'[]'::jsonb or new.input_event_id is not null then
      raise exception 'course achievement work must begin empty in its source transaction';
    end if;
    return new;
  end if;
  if tg_op='DELETE' then
    if old.state not in ('complete','review_required') and not(old.state='building' and pg_trigger_depth()>1 and old.source_changes='[]'::jsonb) then
      raise exception 'course achievement work cannot discard unprocessed evidence';
    end if;
    return old;
  end if;
  if new.id<>old.id or new.mutation_id<>old.mutation_id or new.source_xid<>old.source_xid or new.recorded_at<>old.recorded_at
    or new.bootstrap_ref is distinct from old.bootstrap_ref then raise exception 'course achievement work identity immutable'; end if;
  if old.state='building' then
    if old.source_xid<>txid_current() then raise exception 'foreign course achievement staging transaction'; end if;
    if pg_trigger_depth()<2 and (new.source_changes is distinct from old.source_changes or new.deleted_contexts is distinct from old.deleted_contexts
      or new.input_event_id is distinct from old.input_event_id or new.state<>old.state
      or new.import_manifest is distinct from old.import_manifest or new.historical_item is distinct from old.historical_item) then
      raise exception 'only source hooks and deferred sealing can change staged facts';
    end if;
    if jsonb_array_length(old.source_changes)>0 and (new.subject_ids<>old.subject_ids or new.family_ids<>old.family_ids or new.course_ids<>old.course_ids) then
      raise exception 'course achievement scope already in use';
    end if;
  elsif new.input_event_id<>old.input_event_id or new.subject_ids<>old.subject_ids or new.family_ids<>old.family_ids or new.course_ids<>old.course_ids
    or new.source_changes<>old.source_changes or new.deleted_contexts<>old.deleted_contexts
    or new.import_manifest is distinct from old.import_manifest or new.historical_item is distinct from old.historical_item or new.state='building' then
    raise exception 'sealed work evidence immutable';
  end if;
  return new;
end; $$;
create trigger course_achievement_work_provenance before insert or update or delete on app.course_achievement_work
  for each row execute function app.course_achievement_work_guard();

create function app.course_achievement_closed_context(p_contexts jsonb,p_course uuid) returns jsonb
language sql immutable set search_path=pg_catalog,app set timezone='UTC' as $$
  select value from jsonb_array_elements(p_contexts) with ordinality e(value,ordinal)
    where value->>'course_id'=p_course::text order by ordinal desc limit 1
$$;

create function app.course_achievement_preserve_context() returns trigger
language plpgsql security definer set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; context jsonb; course_id uuid;
begin
  if not app.course_achievement_lock_protocol() then return coalesce(new,old); end if;
  select * into w from app.course_achievement_work where source_xid=txid_current() for update;
  if w.id is null or w.state<>'building' then raise exception 'context closure requires prepared mutation scope'; end if;
  if tg_table_name='course_families' then
    if not w.family_ids@>array[old.id] then raise exception 'context closure outside prepared family'; end if;
    for course_id in select id from app.courses where course_group_id=old.id order by id loop
      context:=app.course_achievement_context(course_id);
      context:=context||jsonb_build_object('applicable',false);
      update app.course_achievement_work set deleted_contexts=deleted_contexts||jsonb_build_array(context) where id=w.id;
    end loop;
  else
    if not(w.course_ids@>array[old.id] or w.family_ids@>array[old.course_group_id]) then raise exception 'context closure outside prepared course'; end if;
    context:=app.course_achievement_context(old.id);
    if context is null then context:=app.course_achievement_closed_context(w.deleted_contexts,old.id); end if;
    if context is not null then
      context:=context||jsonb_build_object('applicable',false,'course_exists',false);
      update app.course_achievement_work set deleted_contexts=deleted_contexts||jsonb_build_array(context) where id=w.id;
    end if;
  end if;
  return coalesce(new,old);
end; $$;

create function app.course_achievement_capture_source() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; b jsonb; a jsonb; fact jsonb; v_subject uuid; v_course uuid; v_families uuid[] := '{}';
  v_context jsonb; v_assessment record; v_version uuid; v_id uuid; v_kind text;
begin
  if not app.course_achievement_lock_protocol() then return null; end if;
  if tg_op<>'INSERT' then b:=to_jsonb(old); end if;
  if tg_op<>'DELETE' then a:=to_jsonb(new); end if;
  if tg_table_name='lesson_completions' then
    if tg_op<>'INSERT' then return null; end if;
    v_subject:=new.user_id; v_course:=new.course_id;
    fact:=jsonb_build_object('kind','completion_available','source_id',new.id,'user_id',new.user_id,
      'course_id',new.course_id,'lesson_id',new.lesson_id,'source_at',new.completed_at);
  elsif tg_table_name='course_enrollments' then
    if tg_op='UPDATE' then
      if (a->>'user_id',a->>'course_id') is distinct from (b->>'user_id',b->>'course_id') then
        raise exception 'course achievement enrollment identity cannot change';
      end if;
      return null;
    end if;
    v_subject:=coalesce(new.user_id,old.user_id); v_course:=coalesce(new.course_id,old.course_id);
    fact:=jsonb_build_object('kind',case when tg_op='INSERT' then 'enrollment_added' else 'enrollment_removed' end,
      'source_id',coalesce(new.id,old.id),'user_id',v_subject,'course_id',v_course);
  elsif tg_table_name='assessment_attempts' then
    if tg_op='DELETE' or new.passed is distinct from true or new.submitted_at is null then return null; end if;
    if tg_op='UPDATE' and old.submitted_at is not null then return null; end if;
    select aa.id,aa.scope,aa.course_id,aa.course_family_id into v_assessment from app.assessment_versions av
      join app.assessments aa on aa.id=av.assessment_id where av.id=new.version_id;
    if v_assessment.scope::text not in ('course','lesson') then return null; end if;
    v_subject:=new.user_id; v_course:=v_assessment.course_id; v_families:=array[v_assessment.course_family_id];
    fact:=jsonb_build_object('kind','subtest_pass_available','source_id',new.id,'user_id',v_subject,'course_id',v_course,
      'assessment_id',v_assessment.id,'version_id',new.version_id,'source_at',new.submitted_at);
  elsif tg_table_name='auth_subjects' then
    if tg_op<>'UPDATE' or old.deletion_state::text in ('tombstoned','anonymized') or new.deletion_state::text not in ('tombstoned','anonymized') then return null; end if;
    v_subject:=new.user_id;
    select coalesce(array_agg(distinct f order by f),'{}') into v_families from (
      select c.course_group_id f from app.course_enrollments e join app.courses c on c.id=e.course_id where e.user_id=v_subject
      union select unnest(e.family_ids) from app.course_achievement_input_events e where e.subject_ids@>array[v_subject]
    ) s;
    fact:=jsonb_build_object('kind','subject_closed','source_id',v_subject,'user_id',v_subject);
  elsif tg_table_name='courses' then
    if tg_op='UPDATE' and (new.title,new.course_group_id,new.visibility,new.required_enrollment_source)
      is not distinct from (old.title,old.course_group_id,old.visibility,old.required_enrollment_source) then return null; end if;
    v_course:=coalesce(new.id,old.id);
    select coalesce(array_agg(distinct x order by x),'{}') into v_families
      from unnest(array[nullif(b->>'course_group_id','')::uuid,nullif(a->>'course_group_id','')::uuid])x where x is not null;
    fact:=jsonb_build_object('kind','course_context_changed','source_id',v_course,'course_id',v_course,'operation',lower(tg_op));

  elsif tg_table_name='course_families' then
    if tg_op='UPDATE' and new.name is not distinct from old.name then return null; end if;
    v_id:=coalesce(new.id,old.id); v_families:=array[v_id];
    fact:=jsonb_build_object('kind','family_context_changed','source_id',v_id,'family_id',v_id,'operation',lower(tg_op));
  elsif tg_table_name='assessments' then
    if tg_op='INSERT' and new.status::text='draft' then return null; end if;
    if tg_op='DELETE' and old.status::text='draft' then return null; end if;
    if tg_op='UPDATE' and (new.status,new.course_id,new.course_family_id,new.lesson_id)
      is not distinct from (old.status,old.course_id,old.course_family_id,old.lesson_id) then return null; end if;
    select coalesce(array_agg(distinct x order by x),'{}') into v_families
      from unnest(array[nullif(b->>'course_family_id','')::uuid,nullif(a->>'course_family_id','')::uuid])x where x is not null;
    v_course:=nullif(coalesce(a,b)->>'course_id','')::uuid;
    fact:=jsonb_build_object('kind','requirements_changed','source_id',coalesce(new.id,old.id),'source_table',tg_table_name);
  elsif tg_table_name='assessment_versions' then
    if tg_op='DELETE' or new.published_at is null then return null; end if;
    if tg_op='UPDATE' and old.published_at is not null then return null; end if;
    select aa.* into v_assessment from app.assessments aa where aa.id=new.assessment_id;
    v_families:=array[v_assessment.course_family_id]; v_course:=v_assessment.course_id;
    fact:=jsonb_build_object('kind','requirements_changed','source_id',new.id,'source_table',tg_table_name);
  elsif tg_table_name='assessment_version_retirements' then
    select aa.* into v_assessment from app.assessment_versions av join app.assessments aa on aa.id=av.assessment_id where av.id=new.version_id;
    v_families:=array[v_assessment.course_family_id]; v_course:=v_assessment.course_id;
    fact:=jsonb_build_object('kind','requirements_changed','source_id',new.id,'source_table',tg_table_name);
  else raise exception 'unregistered course achievement source';
  end if;
  if v_course is not null then
    select coalesce(array_agg(distinct x order by x),'{}') into v_families from (
      select unnest(v_families) x union select course_group_id from app.courses where id=v_course
    ) s where x is not null;
  end if;
  select * into w from app.course_achievement_work where source_xid=txid_current() for update;
  if not found or w.state<>'building' or not w.family_ids@>v_families
    or (v_subject is not null and not w.subject_ids@>array[v_subject])
    or (v_course is not null and not w.course_ids@>array[v_course]
        and not exists(select 1 from app.courses where id=v_course and course_group_id=any(w.family_ids))) then
    raise exception 'course achievement source requires prepared mutation scope';
  end if;
  if v_subject is not null and tg_table_name not in ('auth_subjects','course_enrollments')
    and exists(select 1 from app.auth_subjects where user_id=v_subject and deletion_state::text<>'active') then
    raise exception 'closed subject cannot add qualification facts';
  end if;
  if tg_table_name='course_enrollments' and tg_op='INSERT'
    and exists(select 1 from app.auth_subjects where user_id=v_subject and deletion_state::text<>'active') then
    raise exception 'closed subject cannot add enrollment facts';
  end if;
  update app.course_achievement_work set source_changes=source_changes||jsonb_build_array(fact),
    deleted_contexts=case when v_context is null then deleted_contexts else deleted_contexts||jsonb_build_array(v_context) end
    where id=w.id;
  return null;
end; $$;

create function app.course_achievement_input_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; x jsonb;
begin
  select * into w from app.course_achievement_work where mutation_id=new.mutation_id;
  if pg_trigger_depth()<2 or w.id is null or w.state<>'building' or new.source_xid<>txid_current()
    or w.source_xid<>new.source_xid or new.source_changes<>w.source_changes or new.family_ids<>w.family_ids
    or new.subject_ids<>w.subject_ids then raise exception 'course achievement input must seal observed transaction facts'; end if;
  for x in select value from jsonb_array_elements(new.source_changes) loop
    if jsonb_typeof(x)<>'object' or x->>'kind' not in ('completion_available','subtest_pass_available','enrollment_added',
      'enrollment_removed','course_context_changed','family_context_changed','requirements_changed','subject_closed','bootstrap_control')
      or not x ? 'source_id' or (x->>'source_id')::uuid is null then raise exception 'invalid typed course achievement source'; end if;
  end loop;
  if new.evidence_sha256<>encode(sha256(convert_to(jsonb_build_object('format_version',1,'mutation_id',new.mutation_id,
      'source_changes',new.source_changes,'family_ids',to_jsonb(new.family_ids),'course_ids',to_jsonb(new.course_ids),
      'subject_ids',to_jsonb(new.subject_ids),'snapshot_ids',to_jsonb(new.snapshot_ids),'effective_at',new.effective_at,'historical_proof',new.historical_proof)::text,'UTF8')),'hex') then
    raise exception 'course achievement input digest mismatch';
  end if;
  return new;
end; $$;
create trigger course_achievement_input_source_guard before insert on app.course_achievement_input_events
  for each row execute function app.course_achievement_input_guard();

create function app.course_achievement_snapshot_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare e app.course_achievement_input_events%rowtype; w app.course_achievement_work%rowtype; expected jsonb; actual jsonb;
begin
  select * into e from app.course_achievement_input_events where id=new.input_event_id;
  select * into w from app.course_achievement_work where mutation_id=e.mutation_id;
  if e.source_xid<>txid_current() or w.state<>'building' or not(new.id=any(e.snapshot_ids)) or not(new.course_id=any(e.course_ids)) then
    raise exception 'snapshot is not a member of this uncommitted sealed input group';
  end if;
  if e.kind='verified_historical' then expected:=case when new.course_id=(w.historical_item->>'course_id')::uuid
      then w.historical_item->'requirement_context' else w.historical_item->'enrollment_context' end;
  else expected:=app.course_achievement_context(new.course_id); end if;
  if expected is null then expected:=app.course_achievement_closed_context(w.deleted_contexts,new.course_id); end if;
  actual:=to_jsonb(new)-array['id','input_event_id','evidence_sha256'];
  if expected is null or actual<>expected or new.evidence_sha256<>encode(sha256(convert_to(actual::text,'UTF8')),'hex') then
    raise exception 'course achievement snapshot does not match canonical source context';
  end if;
  return new;
end; $$;
create trigger course_achievement_snapshot_source_guard before insert on app.course_achievement_requirement_snapshots
  for each row execute function app.course_achievement_snapshot_guard();

create function app.course_achievement_group_complete() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare actual_ids uuid[]; declared_ids uuid[];
begin
  select coalesce(array_agg(id order by id),'{}') into actual_ids from app.course_achievement_requirement_snapshots where input_event_id=new.id;
  select coalesce(array_agg(x order by x),'{}') into declared_ids from unnest(new.snapshot_ids)x;
  if actual_ids<>declared_ids or not exists(select 1 from app.course_achievement_work where input_event_id=new.id and state<>'building') then
    raise exception 'course achievement input group is incomplete';
  end if;
  return null;
end; $$;
create constraint trigger course_achievement_group_exact after insert on app.course_achievement_input_events
  deferrable initially deferred for each row execute function app.course_achievement_group_complete();

create function app.course_achievement_seal_work() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; v_courses uuid[]; v_snapshots uuid[]:='{}'; contexts jsonb:='[]';
  c uuid; s uuid; f uuid; context jsonb; e_id bigint; at_time timestamptz; payload jsonb; facts jsonb;
begin
  select * into w from app.course_achievement_work where id=new.id for update;
  if not found or w.state<>'building' then return null; end if;
  if w.source_xid<>txid_current() then raise exception 'cannot seal another transaction'; end if;
  if w.historical_item is null then
    foreach f in array w.family_ids loop
      if exists(select 1 from app.course_families where id=f) then perform app.assessment_lock_family(f); end if;
    end loop;
  end if;
  if w.import_manifest is not null then
    facts:=app.course_achievement_verified_import_facts(w.import_manifest,w.historical_item);
    update app.course_achievement_work set source_changes=facts where id=w.id returning * into w;
  end if;
  if w.bootstrap_ref is not null then
    facts:=jsonb_build_array(jsonb_build_object('kind','bootstrap_control','source_id',w.mutation_id));
    select facts||coalesce(jsonb_agg(jsonb_build_object('kind','completion_available','source_id',lc.id,'user_id',lc.user_id,
      'course_id',lc.course_id,'lesson_id',lc.lesson_id,'source_at',lc.completed_at)),'[]') into facts
      from app.lesson_completions lc where lc.user_id=any(w.subject_ids)
      and (lc.course_id=any(w.course_ids) or lc.course_id in(select id from app.courses where course_group_id=any(w.family_ids)));
    select facts||coalesce(jsonb_agg(jsonb_build_object('kind','enrollment_added','source_id',ce.id,'user_id',ce.user_id,'course_id',ce.course_id)),'[]') into facts
      from app.course_enrollments ce join app.courses cc on cc.id=ce.course_id where ce.user_id=any(w.subject_ids)
      and (ce.course_id=any(w.course_ids) or cc.course_group_id=any(w.family_ids));
    select facts||coalesce(jsonb_agg(jsonb_build_object('kind','subtest_pass_available','source_id',aa.id,'user_id',aa.user_id,
      'course_id',a.course_id,'assessment_id',a.id,'version_id',aa.version_id,'source_at',aa.submitted_at)),'[]') into facts
      from app.assessment_attempts aa join app.assessment_versions av on av.id=aa.version_id join app.assessments a on a.id=av.assessment_id
      where aa.user_id=any(w.subject_ids) and aa.passed is true and aa.submitted_at is not null and a.scope::text in ('course','lesson')
      and a.course_family_id=any(w.family_ids);
    update app.course_achievement_work set source_changes=source_changes||facts where id=w.id returning * into w;
  end if;
  if w.source_changes='[]'::jsonb then delete from app.course_achievement_work where id=w.id; return null; end if;
  select coalesce(array_agg(distinct x order by x),'{}') into v_courses from (
    select id x from app.courses where course_group_id=any(w.family_ids)
    union select unnest(w.course_ids) union select (value->>'course_id')::uuid from jsonb_array_elements(w.deleted_contexts)
  ) all_courses where x is not null;
  if w.historical_item is not null then v_courses:=w.course_ids; end if;
  foreach c in array v_courses loop
    if w.historical_item is not null then context:=case when c=(w.historical_item->>'course_id')::uuid
      then w.historical_item->'requirement_context' else w.historical_item->'enrollment_context' end;
    else context:=app.course_achievement_context(c); end if;
    if context is null then context:=app.course_achievement_closed_context(w.deleted_contexts,c); end if;
    if context is not null then
      s:=gen_random_uuid(); v_snapshots:=array_append(v_snapshots,s);
      contexts:=contexts||jsonb_build_array(context||jsonb_build_object('id',s));
    end if;
  end loop;
  select coalesce(array_agg((value->>'course_id')::uuid order by (value->>'course_id')::uuid),'{}') into v_courses from jsonb_array_elements(contexts);
  if w.historical_item is not null then at_time:=(w.historical_item->>'achieved_at')::timestamptz;
  else at_time:=clock_timestamp(); end if;
  payload:=jsonb_build_object('format_version',1,'mutation_id',w.mutation_id,'source_changes',w.source_changes,
    'family_ids',to_jsonb(w.family_ids),'course_ids',to_jsonb(v_courses),'subject_ids',to_jsonb(w.subject_ids),
    'snapshot_ids',to_jsonb(v_snapshots),'effective_at',at_time,
    'historical_proof',case when w.historical_item is null then null else jsonb_build_object(
      'activation_ref',(select activation_ref from app.course_achievement_protocol_control where id=1),
      'activation_digest',(select activation_digest from app.course_achievement_protocol_control where id=1),
      'import_id',w.mutation_id,'source_ref',w.historical_item->>'source_ref') end);
  insert into app.course_achievement_input_events(mutation_id,source_xid,kind,effective_at,family_ids,course_ids,subject_ids,
    source_changes,snapshot_ids,source_ref,historical_proof,evidence_sha256) values(w.mutation_id,w.source_xid,
    case when w.historical_item is not null then 'verified_historical' when w.bootstrap_ref is null then 'mutation' else 'bootstrap' end,at_time,w.family_ids,v_courses,w.subject_ids,
    w.source_changes,v_snapshots,coalesce(w.historical_item->>'source_ref',w.bootstrap_ref),payload->'historical_proof',encode(sha256(convert_to(payload::text,'UTF8')),'hex')) returning id into e_id;
  for context in select value from jsonb_array_elements(contexts) loop
    insert into app.course_achievement_requirement_snapshots(id,input_event_id,course_id,course_family_id,course_title,family_name,
      course_exists,is_public,is_premium,applicable,family_version_id,resolver_version,lessons,subtests,evidence_sha256)
      values((context->>'id')::uuid,e_id,(context->>'course_id')::uuid,(context->>'course_family_id')::uuid,
      context->>'course_title',context->>'family_name',(context->>'course_exists')::boolean,(context->>'is_public')::boolean,
      (context->>'is_premium')::boolean,(context->>'applicable')::boolean,(context->>'family_version_id')::uuid,1,
      context->'lessons',context->'subtests',encode(sha256(convert_to((context-'id')::text,'UTF8')),'hex'));
  end loop;
  update app.course_achievement_work set state='pending',input_event_id=e_id,import_manifest=null,historical_item=null where id=w.id;
  return null;
end; $$;
create constraint trigger course_achievement_work_must_seal after insert or update on app.course_achievement_work
  deferrable initially deferred for each row execute function app.course_achievement_seal_work();

create function app.course_achievement_evidence_at(p_subject uuid,p_course uuid,p_event bigint) returns jsonb
language plpgsql stable set search_path=pg_catalog,app set timezone='UTC' as $$
declare s app.course_achievement_requirement_snapshots%rowtype; e app.course_achievement_input_events%rowtype;
  requirement jsonb; proof jsonb; completions jsonb:='[]'; passes jsonb:='[]'; enrollment jsonb; qualification jsonb;
begin
  select * into e from app.course_achievement_input_events where id=p_event;
  if not found then return null; end if;
  if exists(select 1 from app.course_achievement_input_events closed cross join lateral jsonb_array_elements(closed.source_changes) f
    where (case when e.kind='verified_historical' then closed.effective_at<=e.effective_at else closed.id<=p_event end) and f->>'kind'='subject_closed' and f->>'user_id'=p_subject::text) then return null; end if;
  select * into s from app.course_achievement_requirement_snapshots where course_id=p_course and input_event_id<=p_event
      and (case when e.kind='verified_historical' then input_event_id=p_event else
        exists(select 1 from app.course_achievement_input_events ei where ei.id=input_event_id and ei.kind<>'verified_historical') end)
    order by input_event_id desc limit 1;
  if not found or not s.applicable then return null; end if;
  with enrollment_history as (
    select distinct on(f->>'source_id') i.id,f from app.course_achievement_input_events i
      cross join lateral jsonb_array_elements(i.source_changes) with ordinality observed(f,ordinal) where i.id<=p_event
      and (case when e.kind='verified_historical' then i.id=p_event else i.kind<>'verified_historical' end)
      and f->>'user_id'=p_subject::text and f->>'kind' in ('enrollment_added','enrollment_removed')
      order by f->>'source_id',i.id desc,ordinal desc
  ) select jsonb_build_object('source_id',h.f->'source_id','input_event_id',h.id,'course_id',h.f->'course_id') into enrollment
    from enrollment_history h join lateral (
      select ss.* from app.course_achievement_requirement_snapshots ss where ss.course_id=(h.f->>'course_id')::uuid
        and ss.input_event_id<=p_event and (case when e.kind='verified_historical' then ss.input_event_id=p_event else
          exists(select 1 from app.course_achievement_input_events ei where ei.id=ss.input_event_id and ei.kind<>'verified_historical') end) order by ss.input_event_id desc limit 1
    ) enrolled_context on true where h.f->>'kind'='enrollment_added'
      and enrolled_context.course_exists and enrolled_context.is_premium and enrolled_context.course_family_id=s.course_family_id
    order by h.id,h.f->>'source_id' limit 1;
  if enrollment is null then return null; end if;
  for requirement in select value from jsonb_array_elements(s.lessons) loop
    proof:=null;
    select jsonb_build_object('source_id',f->'source_id','input_event_id',i.id,'lesson_id',f->'lesson_id','course_id',f->'course_id') into proof
      from app.course_achievement_input_events i cross join lateral jsonb_array_elements(i.source_changes) f
      where i.id<=p_event and (case when e.kind='verified_historical' then i.id=p_event else i.kind<>'verified_historical' end) and f->>'kind'='completion_available' and f->>'user_id'=p_subject::text
      and f->>'lesson_id'=requirement->>'lesson_id' and f->>'course_id'=requirement->>'course_id'
      order by i.id,f->>'source_id' limit 1;
    if proof is null then return null; end if;
    completions:=completions||jsonb_build_array(proof);
  end loop;
  for requirement in select value from jsonb_array_elements(s.subtests) loop
    proof:=null;
    select jsonb_build_object('source_id',f->'source_id','input_event_id',i.id,'assessment_id',f->'assessment_id','version_id',f->'version_id') into proof
      from app.course_achievement_input_events i cross join lateral jsonb_array_elements(i.source_changes) f
      where i.id<=p_event and (case when e.kind='verified_historical' then i.id=p_event else i.kind<>'verified_historical' end) and f->>'kind'='subtest_pass_available' and f->>'user_id'=p_subject::text
      and f->>'assessment_id'=requirement->>'assessment_id' order by i.id,f->>'source_id' limit 1;
    if proof is null then return null; end if;
    passes:=passes||jsonb_build_array(proof);
  end loop;
  qualification:=jsonb_build_object('subject_user_id',p_subject,'course_id',p_course,'course_family_id',s.course_family_id,
    'lessons',s.lessons,'subtests',(select coalesce(jsonb_agg(x-'version_id' order by x->>'assessment_id'),'[]') from jsonb_array_elements(s.subtests)x),
    'completion_ids',(select coalesce(jsonb_agg(x->'source_id' order by x->>'source_id'),'[]') from jsonb_array_elements(completions)x),
    'pass_ids',(select coalesce(jsonb_agg(x->'source_id' order by x->>'source_id'),'[]') from jsonb_array_elements(passes)x),
    'enrollment_id',enrollment->'source_id');
  return jsonb_build_object('requirement_snapshot_id',s.id,'qualifying_input_event_id',p_event,
    'achieved_at',e.effective_at,'date_basis',case when e.kind='verified_historical' then 'verified_historical' when e.kind='bootstrap' then 'bootstrap_control' else 'observed_qualification' end,
    'date_evidence_ref',case when e.kind='verified_historical' then e.source_ref else null end,
    'completion_evidence',completions,'pass_evidence',passes,'enrollment_evidence',enrollment,
    'qualification_sha256',encode(sha256(convert_to(qualification::text,'UTF8')),'hex'));
end; $$;

create function app.course_achievement_insert_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare s app.course_achievement_requirement_snapshots%rowtype; expected jsonb; earlier record; prior jsonb; parent app.course_achievements%rowtype;
begin
  perform app.course_achievement_lock_protocol();
  perform 1 from app.auth_subjects where user_id=new.subject_user_id for share;
  if not found then raise exception 'course achievement subject missing'; end if;
  select * into s from app.course_achievement_requirement_snapshots where id=new.requirement_snapshot_id;
  if not found then raise exception 'course achievement snapshot missing'; end if;
  perform pg_advisory_xact_lock(hashtextextended('course-achievement:'||new.subject_user_id::text||':'||s.course_id::text,0));
  expected:=app.course_achievement_evidence_at(new.subject_user_id,s.course_id,new.qualifying_input_event_id);
  if expected is null or expected->>'requirement_snapshot_id'<>new.requirement_snapshot_id::text
    or new.completion_evidence<>expected->'completion_evidence' or new.pass_evidence<>expected->'pass_evidence'
    or new.enrollment_evidence<>expected->'enrollment_evidence' or new.qualification_sha256<>expected->>'qualification_sha256'
    or new.achieved_at<>(expected->>'achieved_at')::timestamptz or new.date_basis<>expected->>'date_basis'
    or new.date_evidence_ref is distinct from expected->>'date_evidence_ref' then
    raise exception 'course achievement lacks exact sealed qualification evidence';
  end if;
  for earlier in select id from app.course_achievement_input_events where id<new.qualifying_input_event_id
    and (family_ids@>array[s.course_family_id] or subject_ids@>array[new.subject_user_id]) order by id loop
    prior:=app.course_achievement_evidence_at(new.subject_user_id,s.course_id,earlier.id);
    if new.date_basis<>'verified_historical' and prior is not null and prior->>'qualification_sha256'=new.qualification_sha256 then
      raise exception 'course achievement must use first proved qualification event';
    end if;
  end loop;
  if new.previous_revision_id is not null then
    perform 1 from app.course_achievements where id=new.root_achievement_id for update;
    select * into parent from app.course_achievements where id=new.previous_revision_id for update;
    if not found or parent.root_achievement_id<>new.root_achievement_id or parent.subject_user_id<>new.subject_user_id then
      raise exception 'course achievement replacement chain mismatch';
    end if;
  end if;
  if new.evidence_sha256<>encode(sha256(convert_to(expected::text,'UTF8')),'hex') then raise exception 'course achievement evidence digest mismatch'; end if;
  return new;
end; $$;
create trigger course_achievement_proved_insert before insert on app.course_achievements
  for each row execute function app.course_achievement_insert_guard();

create function app.course_achievement_approval_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare target app.course_achievements%rowtype; latest uuid; course_id uuid;
begin
  perform app.course_achievement_lock_protocol();
  select * into target from app.course_achievements where id=new.target_achievement_id;
  if not found or target.root_achievement_id<>new.root_achievement_id or target.evidence_sha256<>new.reviewed_evidence_sha256 then
    raise exception 'course correction approval target/evidence mismatch';
  end if;
  perform 1 from app.auth_subjects where user_id in (new.approved_by,target.subject_user_id) order by user_id for share;
  if not exists(select 1 from app.auth_subjects where user_id=new.approved_by and role::text='admin' and deletion_state::text='active')
    or new.approved_by<>new.bound_person_subject_id then raise exception 'course correction requires bound active personal approver'; end if;
  select s.course_id into course_id from app.course_achievement_requirement_snapshots s where s.id=target.requirement_snapshot_id;
  perform pg_advisory_xact_lock(hashtextextended('course-achievement:'||target.subject_user_id::text||':'||course_id::text,0));
  perform 1 from app.course_achievements where id=new.root_achievement_id for update;
  perform 1 from app.course_achievements where id=new.target_achievement_id for update;
  select id into latest from app.course_achievement_correction_events ce where root_achievement_id=new.root_achievement_id
    and not exists(select 1 from app.course_achievement_correction_events next where next.previous_correction_event_id=ce.id);
  if latest is distinct from new.previous_correction_event_id then raise exception 'course correction approval is stale'; end if;
  if new.target_achievement_id is distinct from coalesce((select coalesce(replacement_achievement_id,target_achievement_id)
    from app.course_achievement_correction_events where id=latest),new.root_achievement_id) then
    raise exception 'course correction approval targets an obsolete revision';
  end if;
  return new;
end; $$;
create trigger course_achievement_approval_exact before insert on app.course_achievement_review_approvals
  for each row execute function app.course_achievement_approval_guard();

create function app.course_achievement_correction_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare approval app.course_achievement_review_approvals%rowtype; replacement app.course_achievements%rowtype; latest uuid; target record;
begin
  perform app.course_achievement_lock_protocol();
  select * into approval from app.course_achievement_review_approvals where id=new.approval_id;
  if not found or approval.target_achievement_id<>new.target_achievement_id or approval.root_achievement_id<>new.root_achievement_id
    or approval.outcome<>new.outcome or approval.previous_correction_event_id is distinct from new.previous_correction_event_id then
    raise exception 'course correction does not execute exact approval';
  end if;
  select a.subject_user_id,s.course_id into target from app.course_achievements a join app.course_achievement_requirement_snapshots s
    on s.id=a.requirement_snapshot_id where a.id=new.target_achievement_id;
  perform 1 from app.auth_subjects where user_id in (new.executed_by,target.subject_user_id) order by user_id for share;
  if not exists(select 1 from app.auth_subjects where user_id=new.executed_by and role::text='admin' and deletion_state::text='active') then
    raise exception 'course correction requires active authorized operator';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('course-achievement:'||target.subject_user_id::text||':'||target.course_id::text,0));
  perform 1 from app.course_achievements where id=new.root_achievement_id for update;
  perform 1 from app.course_achievements where id=new.target_achievement_id for update;
  perform 1 from app.course_achievement_review_approvals where id=new.approval_id for update;
  select id into latest from app.course_achievement_correction_events ce where root_achievement_id=new.root_achievement_id
    and not exists(select 1 from app.course_achievement_correction_events next where next.previous_correction_event_id=ce.id);
  if latest is distinct from new.previous_correction_event_id then raise exception 'course correction chain cannot branch'; end if;
  if new.target_achievement_id is distinct from coalesce((select coalesce(replacement_achievement_id,target_achievement_id)
    from app.course_achievement_correction_events where id=latest),new.root_achievement_id) then
    raise exception 'course correction execution targets an obsolete revision';
  end if;
  if new.outcome='replace' then
    select * into replacement from app.course_achievements where id=new.replacement_achievement_id;
    if not found or replacement.previous_revision_id<>new.target_achievement_id or replacement.root_achievement_id<>new.root_achievement_id
      or replacement.evidence_sha256<>approval.replacement_evidence_sha256 then raise exception 'course correction replacement mismatch'; end if;
  end if;
  return new;
end; $$;
create trigger course_achievement_correction_exact before insert on app.course_achievement_correction_events
  for each row execute function app.course_achievement_correction_guard();

create function app.course_achievement_replacement_requires_correction() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
begin
  if new.previous_revision_id is not null and not exists(select 1 from app.course_achievement_correction_events
    where replacement_achievement_id=new.id and target_achievement_id=new.previous_revision_id and root_achievement_id=new.root_achievement_id) then
    raise exception 'course achievement replacement needs approved correction';
  end if;
  return null;
end; $$;
create constraint trigger course_achievement_replacement_approved after insert on app.course_achievements
  deferrable initially deferred for each row execute function app.course_achievement_replacement_requires_correction();

create function app.credential_conduct_binding_guard() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare c app.credentials%rowtype; a app.assessment_conduct_acceptances%rowtype;
begin
  select * into c from app.credentials where id=new.credential_id;
  select * into a from app.assessment_conduct_acceptances where attempt_id=new.attempt_id;
  if c.id is null or a.attempt_id is null or c.assessment_attempt_id<>new.attempt_id or c.conduct_accepted_at<>a.accepted_at then
    raise exception 'credential conduct binding mismatches original attempt acceptance';
  end if;
  if new.evidence_sha256<>encode(sha256(convert_to(jsonb_build_object('credential_id',c.id,'attempt_id',a.attempt_id,
    'accepted_at',a.accepted_at,'text_version',a.text_version,'bundle_hash',a.bundle_hash)::text,'UTF8')),'hex') then
    raise exception 'credential conduct binding digest mismatch';
  end if;
  return new;
end; $$;
create trigger credential_conduct_binding_exact before insert on app.credential_conduct_acceptance_bindings
  for each row execute function app.credential_conduct_binding_guard();

create function app.credential_requires_conduct_binding() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
begin
  if app.assessment_protocol_is_enforced() and not exists(select 1 from app.credential_conduct_acceptance_bindings
    where credential_id=new.id and attempt_id=new.assessment_attempt_id) then
    raise exception 'credential requires original conduct acceptance binding';
  end if;
  return null;
end; $$;
create constraint trigger credential_has_conduct_binding after insert on app.credentials
  deferrable initially deferred for each row execute function app.credential_requires_conduct_binding();

do $$
declare name text;
begin
  foreach name in array array['courses','course_families','lesson_completions','course_enrollments','assessment_attempts',
    'assessments','assessment_versions','assessment_version_retirements'] loop
    execute format('create trigger "00_cred_protocol_barrier" before insert or update or delete on app.%I for each statement execute function app.course_achievement_protocol_barrier()',name);
    execute format('create trigger zz_cred_capture_source after insert or update or delete on app.%I for each row execute function app.course_achievement_capture_source()',name);
  end loop;
end; $$;
create trigger zz_cred_preserve_course_context before delete on app.courses
  for each row execute function app.course_achievement_preserve_context();
create trigger zz_cred_preserve_family_context before delete on app.course_families
  for each row execute function app.course_achievement_preserve_context();
create trigger zz_cred_subject_closure after update on app.auth_subjects for each row execute function app.course_achievement_capture_source();

do $$
declare name text;
begin
  foreach name in array array['course_achievement_input_events','course_achievement_requirement_snapshots','course_achievements',
    'course_achievement_review_approvals','course_achievement_correction_events','course_achievement_work',
    'course_achievement_protocol_control','credential_conduct_acceptance_bindings'] loop
    execute format('alter table app.%I enable row level security',name);
    execute format('revoke all on table app.%I from public,anon,authenticated',name);
    execute format('grant select on table app.%I to service_role',name);
    if name not in ('course_achievement_work','course_achievement_protocol_control') then
      execute format('create trigger %I before update or delete on app.%I for each row execute function app.course_achievement_immutable()',name||'_immutable',name);
    end if;
  end loop;
end; $$;
grant insert on app.course_achievements,app.course_achievement_review_approvals,app.course_achievement_correction_events,
  app.credential_conduct_acceptance_bindings to service_role;
grant update(state,lease_token,lease_until,attempts,last_error_code,completed_at) on app.course_achievement_work to service_role;
grant delete on app.course_achievement_work to service_role;
create index course_achievement_activation_actor_idx on app.course_achievement_protocol_control(activated_by);

alter function app.course_achievement_capture_source() security definer;
alter function app.course_achievement_seal_work() security definer;
do $$
declare p record;
begin
  for p in select oid::regprocedure signature from pg_proc where pronamespace='app'::regnamespace
    and (proname like 'course_achievement_%' or proname in ('prepare_course_achievement_mutation',
      'credential_conduct_binding_guard','credential_requires_conduct_binding','import_verified_course_achievement_history')) loop
    execute format('revoke all on function %s from public,anon,authenticated',p.signature);
  end loop;
end; $$;
grant execute on function app.prepare_course_achievement_mutation(uuid[],uuid[],uuid[],text),
  app.course_achievement_evidence_at(uuid,uuid,bigint),app.course_achievement_lock_protocol(),
  app.import_verified_course_achievement_history(jsonb,uuid) to service_role;

create or replace function app.canonical_create_course_enrollment(
  p_enrollment_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_source app.course_enrollment_source,
  p_granted_at timestamptz default clock_timestamp(),
  p_enrollment_origin app.course_enrollment_origin
    default 'explicit'::app.course_enrollment_origin
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_required_enrollment_source app.course_enrollment_source;
  v_drip_mode text;
  v_max_lesson_position integer := 0;
  v_initial_unlock_position integer := 0;
  v_enrollment_row app.course_enrollments%rowtype;
  v_existing_course_row app.course_enrollments%rowtype;
  v_existing_intro record;
  v_course_teacher_id uuid;
begin
  perform app.assessment_lock_protocol();
  if p_enrollment_id is null then
    raise exception
      'canonical course enrollment creation requires an explicit enrollment id';
  end if;

  if p_user_id is null then
    raise exception
      'canonical course enrollment creation requires an explicit user id';
  end if;

  if p_course_id is null then
    raise exception
      'canonical course enrollment creation requires an explicit course id';
  end if;

  if p_source is null then
    raise exception
      'canonical course enrollment creation requires an explicit source';
  end if;

  if p_granted_at is null then
    raise exception
      'canonical course enrollment creation requires an explicit granted_at';
  end if;

  if p_enrollment_origin is null then
    raise exception
      'canonical course enrollment creation requires an explicit enrollment origin';
  end if;

  perform app.prepare_course_achievement_mutation(array[p_user_id],array[p_course_id],'{}'::uuid[]);

  if p_source = 'intro'::app.course_enrollment_source then
    perform 1
    from app.auth_subjects
    where user_id = p_user_id
    for update;

    if not found then
      raise exception
        'auth subject % does not exist',
        p_user_id;
    end if;

    if not app.has_active_membership(p_user_id) then
      raise exception
        'intro enrollment requires an active membership for user %',
        p_user_id;
    end if;
  end if;

  select
    c.required_enrollment_source,
    coalesce(max(l.position), 0)::integer,
    c.teacher_id
  into
    v_required_enrollment_source,
    v_max_lesson_position,
    v_course_teacher_id
  from app.courses as c
  left join app.lessons as l
    on l.course_id = c.id
  where c.id = p_course_id
  group by c.id, c.required_enrollment_source, c.teacher_id;

  if not found then
    raise exception
      'courses row % does not exist',
      p_course_id;
  end if;

  if v_required_enrollment_source is null then
    raise exception
      'course % lacks required enrollment source',
      p_course_id;
  end if;

  if p_source <> v_required_enrollment_source then
    raise exception
      'course % requires enrollment source %',
      p_course_id,
      v_required_enrollment_source;
  end if;

  if p_source = 'intro'::app.course_enrollment_source then
    if v_max_lesson_position <= 0 then
      raise exception
        'intro course % requires at least one lesson before enrollment',
        p_course_id;
    end if;

    select *
    into v_existing_course_row
    from app.course_enrollments
    where user_id = p_user_id
      and course_id = p_course_id;

    if found then
      if not (
        p_enrollment_origin = 'explicit'::app.course_enrollment_origin
        and v_existing_course_row.enrollment_origin
          = 'reach_only'::app.course_enrollment_origin
      ) then
        raise exception
          'user % already has an intro enrollment for course %',
          p_user_id,
          p_course_id;
      end if;
    end if;

    if p_enrollment_origin = 'explicit'::app.course_enrollment_origin then
      for v_existing_intro in
        select
          ce.id,
          ce.course_id,
          ce.current_unlock_position,
          coalesce(max(l.position), 0)::integer as max_lesson_position,
          count(l.id)::integer as lesson_count
        from app.course_enrollments as ce
        join app.courses as c
          on c.id = ce.course_id
        left join app.lessons as l
          on l.course_id = ce.course_id
        where ce.user_id = p_user_id
          and c.required_enrollment_source = 'intro'::app.course_enrollment_source
          and ce.source = c.required_enrollment_source
          and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
        group by ce.id, ce.course_id, ce.current_unlock_position
        order by ce.course_id
      loop
        if v_existing_intro.lesson_count <= 0
           or v_existing_intro.max_lesson_position <= 0 then
          raise exception
            'existing intro enrollment % lacks canonical lesson progression state',
            v_existing_intro.id;
        end if;

        if (select s.ended_at
              from app.intro_enrollment_end_state(p_user_id, v_existing_intro.course_id) s
           ) is null
           and not app.teacher_student_import_intro_authorized(p_user_id,p_course_id) then
          raise exception
            'intro course selection locked by incomplete drip for course % '
            'with teacher %',
            v_existing_intro.course_id,
            v_course_teacher_id;
        end if;

      end loop;
    end if;

  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  v_initial_unlock_position := case
    when v_drip_mode = 'custom_lesson_offsets' then
      app.compute_custom_drip_initial_unlock_position(p_course_id)
    when v_max_lesson_position = 0 then 0
    when v_drip_mode = 'legacy_uniform_drip' then 1
    else v_max_lesson_position
  end;

  perform pg_catalog.set_config(
    'app.canonical_enrollment_function_context',
    'on',
    true
  );

  begin
    if v_existing_course_row.id is not null then
      update app.course_enrollments
      set enrollment_origin = 'explicit'::app.course_enrollment_origin
      where id = v_existing_course_row.id
      returning * into v_enrollment_row;
    else
      insert into app.course_enrollments (
        id,
        user_id,
        course_id,
        source,
        granted_at,
        drip_started_at,
        current_unlock_position,
        enrollment_origin
      )
      values (
        p_enrollment_id,
        p_user_id,
        p_course_id,
        p_source,
        p_granted_at,
        p_granted_at,
        v_initial_unlock_position,
        p_enrollment_origin
      )
      on conflict (user_id, course_id) do nothing
      returning * into v_enrollment_row;
    end if;

    perform pg_catalog.set_config(
      'app.canonical_enrollment_function_context',
      'off',
      true
    );
  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_enrollment_function_context',
        'off',
        true
      );
      raise;
  end;

  if v_enrollment_row.id is not null then
    perform app.canonical_grant_initial_enrollment_lesson_access(
      v_enrollment_row.user_id,
      v_enrollment_row.course_id,
      v_enrollment_row.current_unlock_position,
      v_enrollment_row.granted_at,
      'enrollment_initial_unlock_dual_write'
    );
    return v_enrollment_row;
  end if;

  if p_source = 'intro'::app.course_enrollment_source then
    raise exception
      'intro course enrollment for user % and course % was not created',
      p_user_id,
      p_course_id;
  end if;

  select *
  into v_enrollment_row
  from app.course_enrollments
  where user_id = p_user_id
    and course_id = p_course_id;

  if v_enrollment_row.id is null then
    raise exception
      'course_enrollments row for user % and course % was not persisted',
      p_user_id,
      p_course_id;
  end if;

  perform app.canonical_grant_initial_enrollment_lesson_access(
    v_enrollment_row.user_id,
    v_enrollment_row.course_id,
    v_enrollment_row.current_unlock_position,
    v_enrollment_row.granted_at,
    'enrollment_initial_unlock_dual_write'
  );

  return v_enrollment_row;
end;
$$;

create or replace function app.canonical_create_invitation_course_enrollment(
  p_enrollment_id uuid,
  p_invitation_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_granted_at timestamptz default clock_timestamp()
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_invitation app.invitations%rowtype;
  v_required_enrollment_source text;
  v_max_lesson_position integer := 0;
  v_drip_mode text;
  v_initial_unlock_position integer := 0;
  v_enrollment_row app.course_enrollments%rowtype;
begin
  perform app.assessment_lock_protocol();
  if p_enrollment_id is null then
    raise exception
      'invitation course enrollment creation requires an explicit enrollment id';
  end if;

  if p_invitation_id is null then
    raise exception
      'invitation course enrollment creation requires invitation id';
  end if;

  if p_user_id is null then
    raise exception
      'invitation course enrollment creation requires user id';
  end if;

  if p_course_id is null then
    raise exception
      'invitation course enrollment creation requires course id';
  end if;

  if p_granted_at is null then
    raise exception
      'invitation course enrollment creation requires granted_at';
  end if;

  if app.course_achievement_lock_protocol() then
    perform 1 from app.auth_subjects where user_id=p_user_id for update;
  end if;

  select *
  into v_invitation
  from app.invitations
  where id = p_invitation_id
  for update;

  if not found then
    raise exception
      'invitation % does not exist',
      p_invitation_id;
  end if;

  perform app.prepare_course_achievement_mutation(array[p_user_id],array[p_course_id],'{}'::uuid[]);

  select *
  into v_enrollment_row
  from app.course_enrollments
  where user_id = p_user_id
    and course_id = p_course_id
  for update;

  if found then
    if v_enrollment_row.source::text <> 'invitation' then
      raise exception
        'existing course enrollment is not invitation-sourced';
    end if;

    perform app.canonical_grant_initial_enrollment_lesson_access(
      v_enrollment_row.user_id,
      v_enrollment_row.course_id,
      v_enrollment_row.current_unlock_position,
      v_enrollment_row.granted_at,
      'enrollment_initial_unlock_dual_write'
    );

    return v_enrollment_row;
  end if;

  if v_invitation.status::text <> 'active' then
    raise exception
      'invitation course enrollment creation requires active invitation';
  end if;

  if v_invitation.delivery_state::text <> 'deliverable' then
    raise exception
      'invitation course enrollment creation requires deliverable invitation';
  end if;

  if not exists (
    select 1
    from app.invitation_course_grants as icg
    where icg.invitation_id = p_invitation_id
      and icg.course_id = p_course_id
  ) then
    raise exception
      'invitation % does not grant course %',
      p_invitation_id,
      p_course_id;
  end if;

  select
    c.required_enrollment_source::text,
    coalesce(max(l.position), 0)::integer
  into
    v_required_enrollment_source,
    v_max_lesson_position
  from app.courses as c
  left join app.lessons as l
    on l.course_id = c.id
  where c.id = p_course_id
  group by c.id, c.required_enrollment_source;

  if not found then
    raise exception
      'course % does not exist',
      p_course_id;
  end if;

  if v_required_enrollment_source is distinct from 'purchase' then
    raise exception
      'invitation course enrollments require purchase-classified courses';
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  v_initial_unlock_position := case
    when v_drip_mode = 'custom_lesson_offsets' then
      app.compute_custom_drip_initial_unlock_position(p_course_id)
    when v_max_lesson_position = 0 then 0
    when v_drip_mode = 'legacy_uniform_drip' then 1
    else v_max_lesson_position
  end;

  perform pg_catalog.set_config(
    'app.canonical_enrollment_function_context',
    'on',
    true
  );

  begin
    insert into app.course_enrollments (
      id,
      user_id,
      course_id,
      source,
      granted_at,
      drip_started_at,
      current_unlock_position
    )
    values (
      p_enrollment_id,
      p_user_id,
      p_course_id,
      'invitation'::app.course_enrollment_source,
      p_granted_at,
      p_granted_at,
      v_initial_unlock_position
    )
    returning * into v_enrollment_row;

    perform pg_catalog.set_config(
      'app.canonical_enrollment_function_context',
      'off',
      true
    );
  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_enrollment_function_context',
        'off',
        true
      );
      raise;
  end;

  perform app.canonical_grant_initial_enrollment_lesson_access(
    v_enrollment_row.user_id,
    v_enrollment_row.course_id,
    v_enrollment_row.current_unlock_position,
    v_enrollment_row.granted_at,
    'enrollment_initial_unlock_dual_write'
  );

  return v_enrollment_row;
end;
$$;

create or replace function app.canonical_create_teacher_grant_course_enrollment(
  p_enrollment_id uuid,
  p_teacher_user_id uuid,
  p_user_id uuid,
  p_course_id uuid,
  p_granted_at timestamptz default clock_timestamp()
)
returns app.course_enrollments
language plpgsql
security definer
set search_path = pg_catalog, app
as $$
declare
  v_teacher_role app.auth_subject_role;
  v_course_teacher_id uuid;
  v_required_enrollment_source text;
  v_max_lesson_position integer := 0;
  v_drip_mode text;
  v_initial_unlock_position integer := 0;
  v_enrollment_row app.course_enrollments%rowtype;
begin
  perform app.assessment_lock_protocol();
  if p_enrollment_id is null then
    raise exception
      'teacher grant course enrollment creation requires explicit enrollment id';
  end if;

  if p_teacher_user_id is null then
    raise exception
      'teacher grant course enrollment creation requires teacher user id';
  end if;

  if p_user_id is null then
    raise exception
      'teacher grant course enrollment creation requires target user id';
  end if;

  if p_course_id is null then
    raise exception
      'teacher grant course enrollment creation requires course id';
  end if;

  if p_granted_at is null then
    raise exception
      'teacher grant course enrollment creation requires granted_at';
  end if;

  if app.course_achievement_lock_protocol() then
    perform 1 from app.auth_subjects
      where user_id in (p_teacher_user_id,p_user_id) order by user_id for update;
  else
    perform 1
    from app.auth_subjects
    where user_id in (p_teacher_user_id, p_user_id)
    order by user_id
    for no key update;
  end if;

  select role
  into v_teacher_role
  from app.auth_subjects
  where user_id = p_teacher_user_id;

  if not found or v_teacher_role <> 'teacher'::app.auth_subject_role then
    raise exception
      'teacher grant course enrollment creation requires teacher actor';
  end if;

  perform 1
  from app.auth_subjects
  where user_id = p_user_id;

  if not found then
    raise exception
      'teacher grant course enrollment creation requires existing target user';
  end if;

  perform app.prepare_course_achievement_mutation(array[p_teacher_user_id,p_user_id],array[p_course_id],'{}'::uuid[]);

  select
    c.teacher_id,
    c.required_enrollment_source::text,
    coalesce(max(l.position), 0)::integer
  into
    v_course_teacher_id,
    v_required_enrollment_source,
    v_max_lesson_position
  from app.courses as c
  left join app.lessons as l
    on l.course_id = c.id
  where c.id = p_course_id
  group by c.id, c.teacher_id, c.required_enrollment_source;

  if not found then
    raise exception
      'course % does not exist',
      p_course_id;
  end if;

  if v_course_teacher_id <> p_teacher_user_id then
    raise exception
      'teacher grant course enrollment requires teacher-owned course';
  end if;

  if v_required_enrollment_source is distinct from 'purchase' then
    raise exception
      'teacher grant course enrollments require purchase-classified courses';
  end if;

  select *
  into v_enrollment_row
  from app.course_enrollments
  where user_id = p_user_id
    and course_id = p_course_id
  for update;

  if found then
    return v_enrollment_row;
  end if;

  v_drip_mode := app.resolve_course_drip_mode(p_course_id);

  v_initial_unlock_position := case
    when v_drip_mode = 'custom_lesson_offsets' then
      app.compute_custom_drip_initial_unlock_position(p_course_id)
    when v_max_lesson_position = 0 then 0
    when v_drip_mode = 'legacy_uniform_drip' then 1
    else v_max_lesson_position
  end;

  perform pg_catalog.set_config(
    'app.canonical_enrollment_function_context',
    'on',
    true
  );

  begin
    insert into app.course_enrollments (
      id,
      user_id,
      course_id,
      source,
      granted_at,
      drip_started_at,
      current_unlock_position
    )
    values (
      p_enrollment_id,
      p_user_id,
      p_course_id,
      'teacher_manual_grant'::app.course_enrollment_source,
      p_granted_at,
      p_granted_at,
      v_initial_unlock_position
    )
    returning * into v_enrollment_row;

    perform pg_catalog.set_config(
      'app.canonical_enrollment_function_context',
      'off',
      true
    );
  exception
    when others then
      perform pg_catalog.set_config(
        'app.canonical_enrollment_function_context',
        'off',
        true
      );
      raise;
  end;

  perform app.canonical_grant_initial_enrollment_lesson_access(
    v_enrollment_row.user_id,
    v_enrollment_row.course_id,
    v_enrollment_row.current_unlock_position,
    v_enrollment_row.granted_at,
    'teacher_manual_grant_initial_unlock'
  );

  return v_enrollment_row;
end;
$$;

create table app.notification_email_protocol_control (
  protocol_name text primary key check (protocol_name = 'diploma_review_email_v1'),
  protocol_version smallint not null default 1 check (protocol_version = 1),
  enabled boolean not null default false,
  activated_at timestamptz,
  activation_reference text,
  constraint notification_email_control_shape check (
    (not enabled and activated_at is null and activation_reference is null)
    or (enabled and activated_at is not null and activation_reference is not null
        and btrim(activation_reference) <> '')
  )
);
insert into app.notification_email_protocol_control(protocol_name)
values ('diploma_review_email_v1');
alter table app.notification_email_protocol_control enable row level security;
revoke all on app.notification_email_protocol_control from public, anon, authenticated, service_role;

alter table app.notification_deliveries
  add column email_protocol_version smallint,
  add column email_dispatch_state text,
  add column email_idempotency_key text,
  add column email_envelope jsonb,
  add column email_envelope_sha256 text,
  add column email_render_revision text,
  add column email_first_handoff_at timestamptz,
  add column email_retry_until timestamptz,
  add column email_next_attempt_at timestamptz,
  add column email_claim_token uuid,
  add column email_claim_until timestamptz,
  add column email_provider_message_id text,
  add column email_envelope_redacted_at timestamptz;

create function app.notification_email_envelope_valid(p_envelope jsonb)
returns boolean language plpgsql immutable set search_path = pg_catalog, app as $$
declare v_key text; v_value jsonb;
begin
  if jsonb_typeof(p_envelope) is distinct from 'object' then return false; end if;
  if exists (select 1 from jsonb_object_keys(p_envelope) k
       where k not in ('from','to','subject','text','html','headers')) then return false; end if;
  foreach v_key in array array['from','subject'] loop
    if jsonb_typeof(p_envelope->v_key) is distinct from 'string'
       or btrim(p_envelope->>v_key) = ''
       or (p_envelope->>v_key) ~ E'[\r\n]' then return false; end if;
  end loop;
  if jsonb_typeof(p_envelope->'to') is distinct from 'array' then return false; end if;
  if jsonb_array_length(p_envelope->'to') <> 1
     or jsonb_typeof(p_envelope->'to'->0) is distinct from 'string'
     or btrim(p_envelope->'to'->>0) = ''
     or (p_envelope->'to'->>0) ~ E'[\r\n]' then return false; end if;
  if not (p_envelope ? 'text' or p_envelope ? 'html') then return false; end if;
  foreach v_key in array array['text','html'] loop
    if p_envelope ? v_key and (jsonb_typeof(p_envelope->v_key) is distinct from 'string'
       or btrim(p_envelope->>v_key) = '') then return false; end if;
  end loop;
  if p_envelope ? 'headers' then
    if jsonb_typeof(p_envelope->'headers') is distinct from 'object' then return false; end if;
    for v_key, v_value in select * from jsonb_each(p_envelope->'headers') loop
      if v_key not in ('List-Unsubscribe','List-Unsubscribe-Post','X-Entity-Ref-ID','X-Aveli-Notification-ID')
         or jsonb_typeof(v_value) is distinct from 'string'
         or (v_value #>> '{}') ~ E'[\r\n]' then return false; end if;
    end loop;
  end if;
  return true;
end $$;

alter table app.notification_deliveries add constraint notification_email_protocol_shape check (
  (email_protocol_version is null and
    (email_dispatch_state,email_idempotency_key,email_envelope,email_envelope_sha256,
     email_render_revision,email_first_handoff_at,email_retry_until,email_next_attempt_at,
     email_claim_token,email_claim_until,email_provider_message_id,email_envelope_redacted_at) is null)
  or ((email_protocol_version = 1 and channel = 'email'
    and email_dispatch_state in ('ready','inflight','retry_wait','accepted','terminal_failure','unresolved','suppressed')
    and email_idempotency_key = 'aveli-notification-email:v1:' || id::text
    and length(email_idempotency_key) between 1 and 256 and attempts between 0 and 5
    and (error_text is null or error_text in ('account_inactive','permission_revoked','recipient_changed','address_missing',
      'consent_denied','credential_revoked','delivery_blocked','account_deletion','transport_timeout','transport_network_error',
      'transport_cancelled','response_missing_id','lease_expired','retry_limit','retry_deadline','provider_rejected',
      'provider_accepted','provider_retryable'))
    and (email_envelope_sha256 is null or email_envelope_sha256 ~ '^[0-9a-f]{64}$')
    and (email_render_revision is null or btrim(email_render_revision) <> '')
    and (email_envelope is null or app.notification_email_envelope_valid(email_envelope))
    and (email_envelope is null or email_envelope_sha256 =
         encode(sha256(convert_to('notification-email-envelope-v1:' || email_envelope::text,'UTF8')),'hex'))
    and (email_envelope is null or email_envelope_redacted_at is null)
    and ((attempts = 0 and email_first_handoff_at is null and email_retry_until is null
          and last_attempt_at is null and email_claim_token is null and email_claim_until is null
          and email_envelope is null and email_envelope_sha256 is null and email_render_revision is null
          and email_dispatch_state in ('ready','suppressed'))
      or (attempts > 0 and email_first_handoff_at is not null
          and email_retry_until = email_first_handoff_at + interval '23 hours'
          and last_attempt_at is not null and email_claim_token is not null
          and email_claim_until = last_attempt_at + interval '120 seconds'
          and email_envelope_sha256 is not null and email_render_revision is not null))
    and (email_dispatch_state not in ('inflight','retry_wait') or email_envelope is not null)
    and (email_dispatch_state not in ('accepted','terminal_failure','unresolved','suppressed') or email_envelope is null)
    and (email_dispatch_state <> 'accepted' or
         (email_provider_message_id is not null and btrim(email_provider_message_id) <> ''))
    and ((email_dispatch_state in ('ready','inflight','retry_wait') and status = 'pending')
      or (email_dispatch_state = 'accepted' and status in ('sent','suppressed'))
      or (email_dispatch_state in ('terminal_failure','unresolved') and status = 'failed')
      or (email_dispatch_state = 'suppressed' and status = 'suppressed'))
  ) is true)
);
create unique index notification_email_key_unique on app.notification_deliveries(email_idempotency_key)
  where email_idempotency_key is not null;
create index notification_email_due_idx on app.notification_deliveries(email_next_attempt_at,id)
  where email_protocol_version = 1 and email_dispatch_state in ('ready','retry_wait');
create index notification_email_lease_idx on app.notification_deliveries(email_claim_until,id)
  where email_protocol_version = 1 and email_dispatch_state = 'inflight';

create table app.notification_email_dispatch_events (
  id uuid primary key default gen_random_uuid(),
  delivery_id uuid not null references app.notification_deliveries(id),
  event_seq bigint generated always as identity unique,
  event_kind text not null check (event_kind in ('adopted','handoff','provider_accepted','provider_rejected',
    'transport_uncertain','lease_expired','retry_scheduled','retry_exhausted','suppressed','envelope_redacted')),
  attempt_number smallint check (attempt_number between 1 and 5),
  claim_token uuid,
  recorded_at timestamptz not null default clock_timestamp(),
  provider_message_id text check (provider_message_id is null or
    (length(provider_message_id) between 1 and 256 and provider_message_id !~ E'[\r\n]')),
  http_status smallint check (http_status between 100 and 599),
  provider_code text check (provider_code is null or provider_code in (
    'concurrent_idempotent_requests','invalid_idempotent_request','rate_limit_exceeded',
    'validation_error','missing_required_field','invalid_parameter','invalid_api_key',
    'restricted_api_key','daily_quota_exceeded','monthly_quota_exceeded','domain_not_verified',
    'invalid_from_address','not_found','method_not_allowed','application_error','internal_server_error',
    'other_permanent_rejection','other_retryable_error')),
  reason_code text check (reason_code is null or reason_code in (
    'account_inactive','permission_revoked','recipient_changed','address_missing','consent_denied',
    'credential_revoked','delivery_blocked','account_deletion','transport_timeout','transport_network_error',
    'transport_cancelled','response_missing_id','lease_expired','retry_limit','retry_deadline',
    'provider_rejected','provider_accepted','provider_retryable','terminal_redaction')),
  envelope_sha256 text check (envelope_sha256 ~ '^[0-9a-f]{64}$'),
  evidence_sha256 text not null check (evidence_sha256 ~ '^[0-9a-f]{64}$'),
  unique(delivery_id,evidence_sha256),
  constraint notification_email_event_claim_shape check (
    (attempt_number is null and claim_token is null) or (attempt_number is not null and claim_token is not null)),
  constraint notification_email_event_acceptance_shape check (
    (event_kind <> 'provider_accepted' or
      (provider_message_id is not null and btrim(provider_message_id) <> '' and http_status between 200 and 299)) is true),
  constraint notification_email_event_handoff_shape check (
    event_kind not in ('handoff','provider_accepted','provider_rejected','transport_uncertain','lease_expired',
                       'retry_scheduled','retry_exhausted','envelope_redacted')
    or (attempt_number is not null and claim_token is not null and envelope_sha256 is not null))
);
create unique index notification_email_handoff_number on app.notification_email_dispatch_events(delivery_id,attempt_number)
  where event_kind = 'handoff';
create unique index notification_email_handoff_claim on app.notification_email_dispatch_events(delivery_id,claim_token)
  where event_kind = 'handoff';
create unique index notification_email_one_adoption on app.notification_email_dispatch_events(delivery_id)
  where event_kind = 'adopted';
create index notification_email_event_order on app.notification_email_dispatch_events(delivery_id,event_seq);
alter table app.notification_email_dispatch_events enable row level security;
revoke all on app.notification_email_dispatch_events from public, anon, authenticated, service_role;
revoke all on sequence app.notification_email_dispatch_events_event_seq_seq from public, anon, authenticated, service_role;

create function app.notification_email_control_guard() returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare v_id uuid;
begin
  if tg_op = 'DELETE' then raise exception 'notification_email_control_retained'; end if;
  if old.enabled and new is distinct from old then raise exception 'notification_email_activation_immutable'; end if;
  if new.protocol_name is distinct from old.protocol_name or new.protocol_version is distinct from old.protocol_version then
    raise exception 'notification_email_protocol_immutable'; end if;
  if not old.enabled and new.enabled then
    if exists(select 1 from app.notifications n left join app.notification_deliveries d on d.notification_id=n.id and d.channel='email'
        where n.type in ('credential_issued','assessment_review') and
          (d.id is null or (d.status='pending' and d.email_protocol_version is distinct from 1))) then
      raise exception 'notification_email_unclassified_legacy'; end if;
    for v_id in select id from app.notification_deliveries where email_protocol_version=1 loop
      perform app.notification_email_assert_delivery(v_id);
    end loop;
    new.activated_at:=clock_timestamp();
  end if;
  return new;
end $$;
create trigger notification_email_control_guard before update or delete on app.notification_email_protocol_control
  for each row execute function app.notification_email_control_guard();

create function app.notification_email_lock_control() returns trigger language plpgsql set search_path = pg_catalog, app as $$
begin
  perform 1 from app.notification_email_protocol_control
    where protocol_name = 'diploma_review_email_v1' for share;
  if not found then raise exception 'notification_email_control_missing'; end if;
  return null;
end $$;
create trigger notification_email_statement_barrier before insert or update or delete on app.notifications
  for each statement execute function app.notification_email_lock_control();
create trigger notification_email_statement_barrier before insert or update or delete on app.notification_deliveries
  for each statement execute function app.notification_email_lock_control();
create trigger notification_email_statement_barrier before insert or update or delete on app.notification_email_dispatch_events
  for each statement execute function app.notification_email_lock_control();

create function app.notification_email_event_guard() returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare v_handoff app.notification_email_dispatch_events%rowtype; d app.notification_deliveries%rowtype;
begin
  if tg_op <> 'INSERT' then raise exception 'notification_email_events_append_only'; end if;
  select * into strict d from app.notification_deliveries where id=new.delivery_id;
  if new.event_kind='adopted' and (d.channel <> 'email' or d.status <> 'pending' or d.attempts <> 0
      or d.last_attempt_at is not null or not exists(select 1 from app.notifications n where n.id=d.notification_id
         and n.type in ('credential_issued','assessment_review'))) then
    raise exception 'notification_email_adoption_refused'; end if;
  if new.event_kind='handoff' and (d.email_protocol_version is distinct from 1
      or d.email_dispatch_state not in ('ready','retry_wait') or d.attempts >= 5
      or new.attempt_number is distinct from d.attempts+1
      or (d.email_next_attempt_at is not null and new.recorded_at < d.email_next_attempt_at)
      or (d.email_retry_until is not null and new.recorded_at+interval '30 seconds' >= d.email_retry_until)
      or not exists(select 1 from app.notification_email_protocol_control where enabled)) then
    raise exception 'notification_email_handoff_transition'; end if;
  if new.event_kind='handoff' and not exists (
      select 1 from app.notifications n join app.auth_subjects s on s.user_id=n.user_id
       where n.id=d.notification_id and s.deletion_state::text='active' and (
        (n.type='credential_issued' and exists(select 1 from app.credentials c
          where c.id::text=n.payload_json->>'credential_id' and c.user_id=n.user_id and c.status::text='active'))
        or (n.type='assessment_review' and exists(select 1 from app.assessment_review_events e
          where e.id::text=n.payload_json->>'review_event_id' and e.submission_id::text=n.payload_json->>'submission_id'
          and e.event_type in ('requested','withdrawn','approved','returned','invalidated'))))) then
    raise exception 'notification_email_handoff_binding'; end if;
  if new.event_kind = 'adopted' and
    (new.attempt_number is not null or new.claim_token is not null or new.envelope_sha256 is not null) then
    raise exception 'notification_email_adoption_shape';
  end if;
  if new.attempt_number is not null and new.event_kind <> 'handoff' then
    select * into v_handoff from app.notification_email_dispatch_events
      where delivery_id=new.delivery_id and claim_token=new.claim_token and event_kind='handoff';
    if not found or v_handoff.attempt_number <> new.attempt_number
       or v_handoff.envelope_sha256 is distinct from new.envelope_sha256 then
      raise exception 'notification_email_unknown_handoff';
    end if;
  end if;
  new.evidence_sha256 := encode(sha256(convert_to(jsonb_build_object(
    'format','notification-email-event-v1','delivery_id',new.delivery_id,'event_kind',new.event_kind,
    'attempt_number',new.attempt_number,'claim_token',new.claim_token,'provider_message_id',new.provider_message_id,
    'http_status',new.http_status,'provider_code',new.provider_code,'reason_code',new.reason_code,
    'envelope_sha256',new.envelope_sha256)::text,'UTF8')),'hex');
  return new;
end $$;
create trigger notification_email_event_guard before insert or update or delete on app.notification_email_dispatch_events
  for each row execute function app.notification_email_event_guard();

create function app.notification_email_delivery_guard() returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare v_event app.notification_email_dispatch_events%rowtype;
begin
  if tg_op = 'DELETE' then
    if old.email_protocol_version is not null then raise exception 'notification_email_delivery_retained'; end if;
    return old;
  end if;
  if tg_op = 'UPDATE' and old.email_protocol_version = 1 then
    if new.email_protocol_version is distinct from 1 or new.id <> old.id
       or new.notification_id <> old.notification_id or new.channel <> old.channel
       or new.email_idempotency_key <> old.email_idempotency_key then
      raise exception 'notification_email_identity_immutable'; end if;
    if old.attempts > 0 and (
       new.email_first_handoff_at is distinct from old.email_first_handoff_at
       or new.email_retry_until is distinct from old.email_retry_until
       or new.email_envelope_sha256 is distinct from old.email_envelope_sha256
       or new.email_render_revision is distinct from old.email_render_revision
       or (new.email_envelope is not null and new.email_envelope is distinct from old.email_envelope)) then
      raise exception 'notification_email_envelope_frozen'; end if;
    if old.email_envelope_redacted_at is not null and
       new.email_envelope_redacted_at is distinct from old.email_envelope_redacted_at then
      raise exception 'notification_email_redaction_immutable'; end if;
    if old.status = 'suppressed' and new.status <> 'suppressed' then
      raise exception 'notification_email_suppression_monotone'; end if;
    if old.email_dispatch_state = 'accepted' and
       (new.email_dispatch_state <> 'accepted' or new.email_provider_message_id is distinct from old.email_provider_message_id) then
      raise exception 'notification_email_acceptance_monotone'; end if;
    if old.email_dispatch_state in ('terminal_failure','unresolved','suppressed') and
       new.email_dispatch_state not in (old.email_dispatch_state,'accepted') then
      raise exception 'notification_email_terminal_monotone'; end if;
    if new.attempts < old.attempts or new.attempts > old.attempts + 1 then
      raise exception 'notification_email_attempt_sequence'; end if;
    if old.email_dispatch_state='retry_wait' and new.email_dispatch_state='retry_wait'
       and new.email_next_attempt_at is distinct from old.email_next_attempt_at then
      raise exception 'notification_email_retry_schedule_frozen'; end if;
    if new is distinct from old then
      select * into v_event from app.notification_email_dispatch_events e where e.delivery_id=new.id
        and e.event_kind<>'envelope_redacted' and pg_xact_status(e.xmin::text::xid8)='in progress'
        order by e.event_seq desc limit 1;
      if not found then raise exception 'notification_email_event_required'; end if;
      if ((new.email_dispatch_state='inflight' and v_event.event_kind='handoff'
               and new.attempts=old.attempts+1 and new.email_claim_token=v_event.claim_token)
        or (new.email_dispatch_state='accepted' and v_event.event_kind='provider_accepted'
               and new.email_provider_message_id=v_event.provider_message_id)
        or (new.email_dispatch_state='retry_wait' and v_event.event_kind='retry_scheduled'
               and new.email_claim_token=v_event.claim_token
               and new.email_next_attempt_at>=v_event.recorded_at+make_interval(secs=>(30*power(2,new.attempts-1))::integer)
               and new.email_next_attempt_at+interval '30 seconds'<new.email_retry_until)
        or (new.email_dispatch_state in ('terminal_failure','unresolved') and
             (v_event.event_kind='retry_exhausted' or (v_event.event_kind='provider_rejected'
                and v_event.http_status between 400 and 499 and v_event.http_status<>429
                and not (v_event.http_status=409 and v_event.provider_code is not distinct from 'concurrent_idempotent_requests'))))
        or (new.email_dispatch_state='suppressed' and v_event.event_kind='suppressed')) is not true then
        raise exception 'notification_email_transition_evidence_required';
      end if;
    end if;
  end if;
  return new;
end $$;

create function app.notification_email_record_outcome(
 p_delivery_id uuid,p_claim_token uuid,p_outcome text,p_provider_message_id text,p_http_status smallint,
 p_provider_code text,p_reason_code text,p_retry_after_seconds integer)
returns jsonb language plpgsql set search_path = pg_catalog, app as $$
declare d app.notification_deliveries%rowtype; h app.notification_email_dispatch_events%rowtype;
  v_now timestamptz; v_kind text; v_inserted uuid; v_retry boolean; v_uncertain boolean;
  v_next timestamptz; v_terminal text; v_reason text;
begin
  perform 1 from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for share;
  select * into strict d from app.notification_deliveries where id=p_delivery_id for update;
  v_now:=clock_timestamp();
  if d.email_protocol_version is distinct from 1 or p_outcome is null or p_outcome not in ('accepted','rejected','uncertain')
      or (p_retry_after_seconds is not null and p_retry_after_seconds < 0) then
    raise exception 'notification_email_outcome_invalid'; end if;
  select * into h from app.notification_email_dispatch_events where delivery_id=d.id and claim_token=p_claim_token and event_kind='handoff';
  if not found then raise exception 'notification_email_unknown_handoff'; end if;
  if p_outcome='accepted' and (p_provider_message_id is null or btrim(p_provider_message_id)=''
       or p_http_status is null or p_http_status not between 200 and 299) then
    raise exception 'notification_email_acceptance_invalid'; end if;
  if p_outcome='rejected' and (p_provider_message_id is not null or p_http_status is null
       or p_http_status not between 400 and 599) then raise exception 'notification_email_rejection_invalid'; end if;
  if p_outcome='uncertain' and p_provider_message_id is not null then raise exception 'notification_email_uncertain_invalid'; end if;
  v_kind:=case p_outcome when 'accepted' then 'provider_accepted' when 'rejected' then 'provider_rejected' else 'transport_uncertain' end;
  insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,
      provider_message_id,http_status,provider_code,reason_code,envelope_sha256)
    values(d.id,v_kind,h.attempt_number,p_claim_token,v_now,p_provider_message_id,p_http_status,p_provider_code,p_reason_code,h.envelope_sha256)
    on conflict(delivery_id,evidence_sha256) do nothing returning id into v_inserted;
  if v_inserted is null then return to_jsonb(d); end if;
  if p_outcome='accepted' then
    if d.email_dispatch_state='accepted' then return to_jsonb(d); end if;
    if d.email_envelope is not null then
      insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
        values(d.id,'envelope_redacted',h.attempt_number,p_claim_token,v_now,'terminal_redaction',h.envelope_sha256) on conflict do nothing;
    end if;
    update app.notification_deliveries set email_dispatch_state='accepted',
      status=case when status='suppressed' then 'suppressed' else 'sent' end,
      email_provider_message_id=p_provider_message_id,email_next_attempt_at=null,error_text=null,
      email_envelope=null,email_envelope_redacted_at=case when email_envelope is not null then v_now else email_envelope_redacted_at end
      where id=d.id returning * into d;
    return to_jsonb(d);
  end if;
  if d.email_claim_token is distinct from p_claim_token or d.email_dispatch_state <> 'inflight'
      or d.status='suppressed' then return to_jsonb(d); end if;
  v_retry:=p_outcome='uncertain' or p_http_status=429 or p_http_status>=500
      or (p_http_status=409 and p_provider_code='concurrent_idempotent_requests');
  select exists (select 1 from app.notification_email_dispatch_events hh where hh.delivery_id=d.id and hh.event_kind='handoff'
    and (exists(select 1 from app.notification_email_dispatch_events e where e.delivery_id=d.id and e.claim_token=hh.claim_token
           and e.event_kind in ('transport_uncertain','lease_expired'))
      or not exists(select 1 from app.notification_email_dispatch_events e where e.delivery_id=d.id and e.claim_token=hh.claim_token
           and e.event_kind='provider_rejected'))) into v_uncertain;
  v_next:=v_now + make_interval(secs=>greatest((30 * power(2,d.attempts-1))::integer,coalesce(p_retry_after_seconds,0)));
  if v_retry and d.attempts < 5 and v_next + interval '30 seconds' < d.email_retry_until then
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
      values(d.id,'retry_scheduled',h.attempt_number,p_claim_token,v_now,'provider_retryable',h.envelope_sha256) on conflict do nothing;
    update app.notification_deliveries set email_dispatch_state='retry_wait',email_next_attempt_at=v_next,
      error_text=coalesce(p_reason_code,case when p_outcome='uncertain' then 'transport_network_error' else 'provider_retryable' end)
      where id=d.id returning * into d;
    return to_jsonb(d);
  end if;
  v_terminal:=case when v_uncertain then 'unresolved' else 'terminal_failure' end;
  v_reason:=case when d.attempts>=5 then 'retry_limit'
    when v_retry then 'retry_deadline' else 'provider_rejected' end;
  if v_retry then
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
      values(d.id,'retry_exhausted',h.attempt_number,p_claim_token,v_now,v_reason,h.envelope_sha256) on conflict do nothing;
  end if;
  if d.email_envelope is not null then
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
      values(d.id,'envelope_redacted',h.attempt_number,p_claim_token,v_now,'terminal_redaction',h.envelope_sha256) on conflict do nothing;
  end if;
  update app.notification_deliveries set email_dispatch_state=v_terminal,status='failed',email_next_attempt_at=null,
    email_envelope=null,email_envelope_redacted_at=coalesce(email_envelope_redacted_at,v_now),error_text=v_reason
    where id=d.id returning * into d;
  return to_jsonb(d);
end $$;

create function app.notification_email_expire_claim(p_delivery_id uuid,p_claim_token uuid)
returns jsonb language plpgsql set search_path = pg_catalog, app as $$
declare d app.notification_deliveries%rowtype; v_now timestamptz; v_next timestamptz; v_inserted uuid; v_reason text;
begin
  perform 1 from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for share;
  select * into strict d from app.notification_deliveries where id=p_delivery_id for update;
  v_now:=clock_timestamp();
  if d.email_protocol_version is distinct from 1 or p_claim_token is null then raise exception 'notification_email_claim_invalid'; end if;
  if d.email_claim_token is distinct from p_claim_token or d.email_dispatch_state <> 'inflight' then
    if exists(select 1 from app.notification_email_dispatch_events where delivery_id=d.id and claim_token=p_claim_token and event_kind='lease_expired') then
      return to_jsonb(d);
    end if;
    raise exception 'notification_email_claim_not_current';
  end if;
  if d.email_claim_until>v_now then raise exception 'notification_email_claim_not_expired'; end if;
  insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
    values(d.id,'lease_expired',d.attempts,p_claim_token,v_now,'lease_expired',d.email_envelope_sha256)
    on conflict(delivery_id,evidence_sha256) do nothing returning id into v_inserted;
  if v_inserted is null then return to_jsonb(d); end if;
  v_next:=v_now+make_interval(secs=>(30*power(2,d.attempts-1))::integer);
  if d.attempts<5 and v_next+interval '30 seconds'<d.email_retry_until then
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
      values(d.id,'retry_scheduled',d.attempts,p_claim_token,v_now,'lease_expired',d.email_envelope_sha256) on conflict do nothing;
    update app.notification_deliveries set email_dispatch_state='retry_wait',email_next_attempt_at=v_next,error_text='lease_expired'
      where id=d.id returning * into d;
  else
    v_reason:=case when d.attempts>=5 then 'retry_limit' else 'retry_deadline' end;
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
      values(d.id,'retry_exhausted',d.attempts,p_claim_token,v_now,v_reason,d.email_envelope_sha256) on conflict do nothing;
    if d.email_envelope is not null then
      insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
        values(d.id,'envelope_redacted',d.attempts,p_claim_token,v_now,'terminal_redaction',d.email_envelope_sha256) on conflict do nothing;
    end if;
    update app.notification_deliveries set email_dispatch_state='unresolved',status='failed',error_text=v_reason,
      email_next_attempt_at=null,email_envelope=null,email_envelope_redacted_at=coalesce(email_envelope_redacted_at,v_now)
      where id=d.id returning * into d;
  end if;
  return to_jsonb(d);
end $$;

create function app.notification_email_suppress(p_delivery_id uuid,p_reason_code text)
returns jsonb language plpgsql set search_path = pg_catalog, app as $$
declare d app.notification_deliveries%rowtype; v_now timestamptz;
begin
  perform 1 from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for share;
  select * into strict d from app.notification_deliveries where id=p_delivery_id for update;
  v_now:=clock_timestamp();
  if d.email_protocol_version is distinct from 1 or p_reason_code is null or p_reason_code not in (
      'account_inactive','permission_revoked','recipient_changed','address_missing','consent_denied',
      'credential_revoked','delivery_blocked','account_deletion') then raise exception 'notification_email_suppression_invalid'; end if;
  if d.status <> 'pending' then return to_jsonb(d); end if;
  insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
    values(d.id,'suppressed',nullif(d.attempts,0)::smallint,d.email_claim_token,v_now,p_reason_code,d.email_envelope_sha256)
    on conflict do nothing;
  if d.email_envelope is not null then
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,reason_code,envelope_sha256)
      values(d.id,'envelope_redacted',d.attempts,d.email_claim_token,v_now,p_reason_code,d.email_envelope_sha256) on conflict do nothing;
  end if;
  update app.notification_deliveries set email_dispatch_state='suppressed',status='suppressed',error_text=p_reason_code,
    email_next_attempt_at=null,email_envelope=null,
    email_envelope_redacted_at=case when email_envelope is not null then v_now else email_envelope_redacted_at end
    where id=d.id returning * into d;
  return to_jsonb(d);
end $$;

create function app.notification_email_activate_v1(p_activation_reference text)
returns jsonb language plpgsql set search_path = pg_catalog, app as $$
declare c app.notification_email_protocol_control%rowtype; v_id uuid;
begin
  select * into strict c from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for update;
  if p_activation_reference is null or btrim(p_activation_reference)='' then raise exception 'notification_email_activation_reference_required'; end if;
  if c.enabled then
    if c.activation_reference <> p_activation_reference then raise exception 'notification_email_activation_immutable'; end if;
    return to_jsonb(c);
  end if;
  if exists(select 1 from app.notifications n left join app.notification_deliveries d on d.notification_id=n.id and d.channel='email'
      where n.type in ('credential_issued','assessment_review') and
        (d.id is null or (d.status='pending' and d.email_protocol_version is distinct from 1))) then
    raise exception 'notification_email_unclassified_legacy'; end if;
  for v_id in select id from app.notification_deliveries where email_protocol_version=1 loop
    perform app.notification_email_assert_delivery(v_id);
  end loop;
  update app.notification_email_protocol_control set enabled=true,activated_at=clock_timestamp(),activation_reference=p_activation_reference
    where protocol_name=c.protocol_name returning * into c;
  return to_jsonb(c);
end $$;

create or replace function app.assessment_lock_protocol() returns boolean language plpgsql set search_path = pg_catalog, app as $$
declare v_enforced boolean;
begin
  select enforced_at is not null into strict v_enforced from app.assessment_attempt_protocol_control where id=1 for share;
  perform 1 from app.course_achievement_protocol_control where id=1 for share;
  if not found then raise exception 'course_achievement_protocol_missing'; end if;
  perform 1 from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for share;
  if not found then raise exception 'notification_email_control_missing'; end if;
  return v_enforced;
end $$;
create function app.notification_email_subject_statement_barrier() returns trigger language plpgsql set search_path = pg_catalog, app as $$
begin perform app.assessment_lock_protocol(); return null; end $$;
create trigger a00_diploma_subject_protocol_barrier before insert or update or delete on app.auth_subjects
  for each statement execute function app.notification_email_subject_statement_barrier();

create function app.notification_email_subject_check() returns trigger language plpgsql set search_path = pg_catalog, app as $$
begin
  if exists(select 1 from app.auth_subjects where user_id=new.user_id and deletion_state::text<>'active')
    and exists(select 1 from app.notifications n join app.notification_deliveries d on d.notification_id=n.id
      where n.user_id=new.user_id and d.email_protocol_version=1 and (d.status='pending' or d.email_envelope is not null)) then
    raise exception 'notification_email_ada_hook_required';
  end if;
  return null;
end $$;
create constraint trigger notification_email_subject_check after update on app.auth_subjects
  deferrable initially deferred for each row execute function app.notification_email_subject_check();

create trigger notification_email_delivery_guard before insert or update or delete on app.notification_deliveries
  for each row execute function app.notification_email_delivery_guard();

create function app.notification_email_assert_delivery(p_delivery_id uuid) returns void language plpgsql set search_path = pg_catalog, app as $$
declare d app.notification_deliveries%rowtype; h app.notification_email_dispatch_events%rowtype; v_count integer;
begin
  select * into d from app.notification_deliveries where id=p_delivery_id;
  if not found then return; end if;
  if d.email_protocol_version is null then return; end if;
  if not exists (select 1 from app.notifications n where n.id=d.notification_id
    and n.type in ('credential_issued','assessment_review')) then raise exception 'notification_email_type_invalid'; end if;
  if not exists (select 1 from app.notification_email_dispatch_events where delivery_id=d.id and event_kind='adopted') then
    raise exception 'notification_email_adoption_required'; end if;
  select count(*) into v_count from app.notification_email_dispatch_events where delivery_id=d.id and event_kind='handoff';
  if v_count <> d.attempts then raise exception 'notification_email_handoff_count'; end if;
  if d.attempts > 0 then
    select * into h from app.notification_email_dispatch_events where delivery_id=d.id and event_kind='handoff'
      order by attempt_number desc limit 1;
    if h.attempt_number <> d.attempts or h.claim_token is distinct from d.email_claim_token
       or h.recorded_at is distinct from d.last_attempt_at or h.envelope_sha256 is distinct from d.email_envelope_sha256
       or d.email_first_handoff_at is distinct from (select recorded_at from app.notification_email_dispatch_events
          where delivery_id=d.id and event_kind='handoff' and attempt_number=1) then
      raise exception 'notification_email_handoff_projection'; end if;
  end if;
  if d.email_dispatch_state = 'accepted' and not exists (select 1 from app.notification_email_dispatch_events
      where delivery_id=d.id and event_kind='provider_accepted' and provider_message_id=d.email_provider_message_id) then
    raise exception 'notification_email_acceptance_required'; end if;
  if d.email_dispatch_state = 'retry_wait' and not exists (select 1 from app.notification_email_dispatch_events
      where delivery_id=d.id and event_kind='retry_scheduled' and claim_token=d.email_claim_token) then
    raise exception 'notification_email_retry_required'; end if;
  if d.email_dispatch_state in ('terminal_failure','unresolved') and not exists (select 1 from app.notification_email_dispatch_events
      where delivery_id=d.id and event_kind in ('retry_exhausted','provider_rejected') and claim_token=d.email_claim_token) then
    raise exception 'notification_email_terminal_evidence_required'; end if;
  if d.status = 'suppressed' and not exists (select 1 from app.notification_email_dispatch_events
      where delivery_id=d.id and event_kind='suppressed') then raise exception 'notification_email_suppression_required'; end if;
  if d.email_envelope_redacted_at is not null and not exists (select 1 from app.notification_email_dispatch_events
      where delivery_id=d.id and event_kind='envelope_redacted') then raise exception 'notification_email_redaction_required'; end if;
end $$;
create function app.notification_email_delivery_check() returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare v_id uuid; v_notification uuid; v_enabled boolean; v_type text; v_protocol smallint;
begin
  if tg_table_name='notification_email_dispatch_events' then v_id:=new.delivery_id;
  elsif tg_op='DELETE' then v_id:=old.id;
  else v_id:=new.id; end if;
  perform app.notification_email_assert_delivery(v_id);
  if tg_table_name='notification_email_dispatch_events' then return null; end if;
  v_notification := case when tg_op='DELETE' then old.notification_id else new.notification_id end;
  select enabled into v_enabled from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1';
  select type into v_type from app.notifications where id=v_notification;
  if v_enabled and v_type in ('credential_issued','assessment_review') then
    select email_protocol_version into v_protocol from app.notification_deliveries
      where notification_id=v_notification and channel='email';
    if v_protocol is distinct from 1 then raise exception 'notification_email_protocol_required'; end if;
  end if;
  return null;
end $$;
create constraint trigger notification_email_delivery_check after insert or update or delete on app.notification_deliveries
  deferrable initially deferred for each row execute function app.notification_email_delivery_check();
create constraint trigger notification_email_event_check after insert on app.notification_email_dispatch_events
  deferrable initially deferred for each row execute function app.notification_email_delivery_check();

create function app.notification_email_notification_check() returns trigger language plpgsql set search_path = pg_catalog, app as $$
declare v_enabled boolean;
begin
  if tg_op = 'UPDATE' and (new.user_id,new.type,new.payload_json,new.dedup_key)
      is not distinct from (old.user_id,old.type,old.payload_json,old.dedup_key) then return null; end if;
  if tg_op <> 'INSERT' and exists (select 1 from app.notification_deliveries
      where notification_id=old.id and email_protocol_version=1) then
    raise exception 'notification_email_intent_immutable'; end if;
  if tg_op='DELETE' then return null; end if;
  select enabled into v_enabled from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1';
  if v_enabled and new.type in ('credential_issued','assessment_review') and not exists (
      select 1 from app.notification_deliveries where notification_id=new.id and channel='email' and email_protocol_version=1) then
    raise exception 'notification_email_intent_requires_delivery'; end if;
  return null;
end $$;
create constraint trigger notification_email_notification_check after insert or update or delete on app.notifications
  deferrable initially deferred for each row execute function app.notification_email_notification_check();

create function app.notification_email_adopt(p_delivery_id uuid) returns jsonb language plpgsql set search_path = pg_catalog, app as $$
declare d app.notification_deliveries%rowtype; v_type text;
begin
  perform 1 from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for share;
  select * into strict d from app.notification_deliveries where id=p_delivery_id for update;
  if d.email_protocol_version=1 then return to_jsonb(d); end if;
  select type into v_type from app.notifications where id=d.notification_id;
  if d.channel <> 'email' or v_type not in ('credential_issued','assessment_review')
     or d.status <> 'pending' or d.attempts <> 0 or d.last_attempt_at is not null then
    raise exception 'notification_email_adoption_refused'; end if;
  insert into app.notification_email_dispatch_events(delivery_id,event_kind) values(d.id,'adopted');
  update app.notification_deliveries set email_protocol_version=1,email_dispatch_state='ready',
    email_idempotency_key='aveli-notification-email:v1:' || id::text,error_text=null
    where id=d.id returning * into d;
  return to_jsonb(d);
end $$;

create function app.notification_email_prepare_handoff(p_delivery_id uuid,p_claim_token uuid,p_envelope jsonb,p_render_revision text)
returns jsonb language plpgsql set search_path = pg_catalog, app as $$
declare d app.notification_deliveries%rowtype; n app.notifications%rowtype; v_now timestamptz; v_enabled boolean;
  v_hash text; v_reason text; v_uncertain boolean;
begin
  select enabled into v_enabled from app.notification_email_protocol_control where protocol_name='diploma_review_email_v1' for share;
  if not coalesce(v_enabled,false) then raise exception 'notification_email_protocol_disabled'; end if;
  select * into strict d from app.notification_deliveries where id=p_delivery_id for update;
  v_now:=clock_timestamp();
  select * into strict n from app.notifications where id=d.notification_id;
  if d.email_protocol_version is distinct from 1 or p_claim_token is null then raise exception 'notification_email_handoff_invalid'; end if;
  if not exists (select 1 from app.auth_subjects where user_id=n.user_id and deletion_state::text='active') then
    raise exception 'notification_email_account_inactive'; end if;
  if n.type='credential_issued' then
    if not exists (select 1 from app.credentials c where c.id::text=n.payload_json->>'credential_id'
      and c.user_id=n.user_id and c.status::text='active') then raise exception 'notification_email_credential_binding'; end if;
  elsif n.type='assessment_review' then
    if not exists (select 1 from app.assessment_review_events e join app.assessment_review_submissions s on s.id=e.submission_id
      where e.id::text=n.payload_json->>'review_event_id' and s.id::text=n.payload_json->>'submission_id'
      and e.event_type in ('requested','withdrawn','approved','returned','invalidated')) then
      raise exception 'notification_email_review_binding'; end if;
  else raise exception 'notification_email_type_invalid'; end if;
  if d.email_dispatch_state not in ('ready','retry_wait') then raise exception 'notification_email_not_ready'; end if;
  if d.attempts > 0 and (d.attempts >= 5 or v_now + interval '30 seconds' >= d.email_retry_until) then
    v_reason := case when d.attempts >= 5 then 'retry_limit' else 'retry_deadline' end;
    select exists (select 1 from app.notification_email_dispatch_events h where h.delivery_id=d.id and h.event_kind='handoff'
      and (exists(select 1 from app.notification_email_dispatch_events e where e.delivery_id=d.id and e.claim_token=h.claim_token
             and e.event_kind in ('transport_uncertain','lease_expired'))
        or not exists(select 1 from app.notification_email_dispatch_events e where e.delivery_id=d.id and e.claim_token=h.claim_token
             and e.event_kind='provider_rejected'))) into v_uncertain;
    insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,reason_code,envelope_sha256)
      values(d.id,'retry_exhausted',d.attempts,d.email_claim_token,v_reason,d.email_envelope_sha256) on conflict do nothing;
    if d.email_envelope is not null then
      insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,reason_code,envelope_sha256)
        values(d.id,'envelope_redacted',d.attempts,d.email_claim_token,'terminal_redaction',d.email_envelope_sha256) on conflict do nothing;
    end if;
    update app.notification_deliveries set email_dispatch_state=case when v_uncertain then 'unresolved' else 'terminal_failure' end,
      status='failed',error_text=v_reason,email_envelope=null,email_envelope_redacted_at=coalesce(email_envelope_redacted_at,v_now),
      email_next_attempt_at=null where id=d.id returning * into d;
    return to_jsonb(d) || jsonb_build_object('handoff_created',false,'maintenance_outcome','retry_exhausted');
  end if;
  if d.email_next_attempt_at is not null and d.email_next_attempt_at>v_now then raise exception 'notification_email_not_due'; end if;
  if exists(select 1 from app.notification_email_dispatch_events where delivery_id=d.id and claim_token=p_claim_token) then
    raise exception 'notification_email_claim_reused'; end if;
  if not app.notification_email_envelope_valid(p_envelope) or p_render_revision is null or btrim(p_render_revision)='' then
    raise exception 'notification_email_envelope_invalid'; end if;
  v_hash := encode(sha256(convert_to('notification-email-envelope-v1:' || p_envelope::text,'UTF8')),'hex');
  if d.attempts>0 and (p_envelope is distinct from d.email_envelope or p_render_revision is distinct from d.email_render_revision) then
    raise exception 'notification_email_envelope_frozen'; end if;
  insert into app.notification_email_dispatch_events(delivery_id,event_kind,attempt_number,claim_token,recorded_at,envelope_sha256)
    values(d.id,'handoff',(d.attempts+1)::smallint,p_claim_token,v_now,v_hash);
  update app.notification_deliveries set attempts=attempts+1,last_attempt_at=v_now,email_dispatch_state='inflight',
    email_envelope=p_envelope,email_envelope_sha256=v_hash,email_render_revision=p_render_revision,
    email_first_handoff_at=coalesce(email_first_handoff_at,v_now),email_retry_until=coalesce(email_retry_until,v_now+interval '23 hours'),
    email_claim_token=p_claim_token,email_claim_until=v_now+interval '120 seconds',email_next_attempt_at=null,error_text=null
    where id=d.id returning * into d;
  return to_jsonb(d) || jsonb_build_object('handoff_created',true);
end $$;

do $$ declare f record; begin
  for f in select p.oid::regprocedure as signature from pg_proc p join pg_namespace n on n.oid=p.pronamespace
      where n.nspname='app' and p.proname like 'notification_email_%' loop
    execute format('revoke all on function %s from public, anon, authenticated, service_role',f.signature);
  end loop;
end $$;
