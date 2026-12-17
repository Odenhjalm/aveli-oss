alter table app.course_achievement_work
  drop constraint course_achievement_work_source_xid_key;
create unique index course_achievement_work_ordinary_source_xid_key
  on app.course_achievement_work(source_xid)
  where historical_item is null and input_event_id is null;
create index course_achievement_work_source_xid_lookup_idx
  on app.course_achievement_work(source_xid);

alter table app.course_achievement_input_events
  drop constraint course_achievement_input_events_source_xid_key;
create unique index course_achievement_input_ordinary_source_xid_key
  on app.course_achievement_input_events(source_xid)
  where kind <> 'verified_historical';

create or replace function app.prepare_course_achievement_mutation(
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
  select cw.* into w from app.course_achievement_work cw where cw.source_xid=txid_current()
    and cw.historical_item is null
    and not exists(select 1 from app.course_achievement_input_events ce
      where ce.id=cw.input_event_id and ce.kind='verified_historical');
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

create or replace function app.course_achievement_preserve_context() returns trigger
language plpgsql security definer set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; context jsonb; course_id uuid;
begin
  if not app.course_achievement_lock_protocol() then return coalesce(new,old); end if;
  select cw.* into w from app.course_achievement_work cw where cw.source_xid=txid_current()
    and cw.historical_item is null
    and not exists(select 1 from app.course_achievement_input_events ce
      where ce.id=cw.input_event_id and ce.kind='verified_historical') for update;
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

create or replace function app.course_achievement_capture_source() returns trigger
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
  select cw.* into w from app.course_achievement_work cw where cw.source_xid=txid_current()
    and cw.historical_item is null
    and not exists(select 1 from app.course_achievement_input_events ce
      where ce.id=cw.input_event_id and ce.kind='verified_historical') for update;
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

create or replace function app.course_achievement_seal_work() returns trigger
language plpgsql set search_path=pg_catalog,app set timezone='UTC' as $$
declare w app.course_achievement_work%rowtype; v_courses uuid[]; v_snapshots uuid[]:='{}'; contexts jsonb:='[]';
  c uuid; s uuid; f uuid; context jsonb; e_id bigint; at_time timestamptz; payload jsonb; facts jsonb;
begin
  select * into w from app.course_achievement_work where id=new.id for update;
  if not found or w.state<>'building' then return null; end if;
  if pg_trigger_depth()>1 and (w.historical_item is not null or w.bootstrap_ref is not null) then return null; end if;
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
