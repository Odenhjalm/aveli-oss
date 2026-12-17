alter table app.assessment_versions drop constraint assessment_versions_published_is_complete_check;
alter table app.assessment_versions add constraint assessment_versions_published_is_complete_check
  check (published_at is null or question_bank_hash is not null);

create or replace function app.assessment_assert_question_pair(p_question_id uuid,p_aveli boolean default false,p_validate_source boolean default true)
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
    if v_q.question_scope in ('lesson','course') and (v_q.explanation is null
      or btrim(v_q.explanation,U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000')='') then
      raise exception 'assessment_integrity_invalid' using errcode='23514';
    end if;
    if not p_validate_source then return; end if;
    if v_q.authored_by_authority::text<>'teacher' then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
    if v_q.source_block_ref='{}'::jsonb then return; end if;
    v_lesson:=app.assessment_source_lesson_id(v_q.source_block_ref);
    if v_lesson is null then
      raise exception 'assessment_source_invalid' using errcode='23514';
    end if;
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

create or replace function app.assessment_assert_publication(p_version_id uuid) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare v_a record;v_q uuid;v_n integer;v_steps integer;v_step record;v_min integer;v_have integer;v_pos integer:=0;v_unattributed integer;v_missing integer:=0;
begin
  select a.*,v.published_at,v.lesson_ids into v_a from app.assessment_versions v join app.assessments a on a.id=v.assessment_id where v.id=p_version_id;
  if not found or v_a.published_at is null then return; end if;
  select count(*) into v_n from app.assessment_questions where version_id=p_version_id;
  v_min:=case when v_a.scope='family' then 3*v_a.served_question_count else 25 end;
  if v_n<v_min or exists(select 1 from app.assessment_questions where version_id=p_version_id and approved_at is null) then
    raise exception 'assessment_publication_bank_incomplete' using errcode='23514';
  end if;
  for v_q in select id from app.assessment_questions where version_id=p_version_id loop perform app.assessment_assert_question_pair(v_q,false); end loop;
  if exists(select 1 from app.assessment_questions q where q.version_id=p_version_id
    and q.source_block_ref<>'{}'::jsonb
    and (app.assessment_source_lesson_id(q.source_block_ref)=any(v_a.lesson_ids)) is not true) then
    raise exception 'assessment_source_invalid' using errcode='23514';
  end if;
  if v_a.scope='family' then
    if v_a.served_question_count not between 20 and 25 then raise exception 'assessment_draw_invalid' using errcode='23514'; end if;
    select count(*) into v_steps from app.courses where course_group_id=v_a.course_family_id and visibility='public' and required_enrollment_source='purchase';
    if v_steps<2 then raise exception 'family_not_diploma_eligible' using errcode='23514'; end if;
    select count(*) into v_unattributed from app.assessment_questions
      where version_id=p_version_id and authored_by_authority='teacher'
        and source_block_ref='{}'::jsonb and approved_at is not null;
    for v_step in select id from app.courses where course_group_id=v_a.course_family_id and visibility='public'
      and required_enrollment_source='purchase' order by group_position,id loop
      v_pos:=v_pos+1;
      select count(*) into v_have from app.assessment_questions q join app.lessons l
        on l.id=app.assessment_source_lesson_id(q.source_block_ref) where q.version_id=p_version_id and l.course_id=v_step.id and not l.retired;
      v_missing:=v_missing+greatest(0,
        v_min/v_steps + case when v_pos=v_steps then v_min%v_steps else 0 end - v_have);
    end loop;
    if v_missing>v_unattributed then
      raise exception 'assessment_step_quota_missing' using errcode='23514';
    end if;
    if not exists(select 1 from app.assessment_review_heads where assessment_version_id=p_version_id and state='published') then
      raise exception 'assessment_review_publication_missing' using errcode='23514';
    end if;
  elsif v_a.served_question_count<>5 then
    raise exception 'assessment_draw_invalid' using errcode='23514';
  end if;
end $$;

revoke all on function app.assessment_assert_question_pair(uuid,boolean,boolean) from public,anon,authenticated,service_role;
revoke all on function app.assessment_assert_publication(uuid) from public,anon,authenticated,service_role;
