create function app.assessment_source_lesson_id(p_source jsonb) returns uuid
language plpgsql immutable parallel safe security invoker set search_path=pg_catalog,app as $$
declare
  v_hex text;
  v_ascii text:='';
  v_char text;
  v_cp integer;
  v_base integer;
  v_i integer;
  v_decimal_bases constant integer[]:=array[
    1632,1776,1984,2406,2534,2662,2790,2918,3046,3174,3302,3430,3558,
    3664,3792,3872,4160,4240,6112,6160,6470,6608,6784,6800,6992,
    7088,7232,7248,42528,43216,43264,43472,43504,43600,44016,65296,
    66720,68912,69734,69872,69942,70096,70384,70736,70864,71248,
    71360,71472,71904,72016,72784,73040,73120,92768,92864,93008,
    120782,120792,120802,120812,120822,123200,123632,125264,130032
  ];
begin
  if jsonb_typeof(p_source) is distinct from 'object'
    or jsonb_typeof(p_source->'lesson_id') is distinct from 'string' then
    return null;
  end if;
  v_hex:=replace(btrim(replace(replace(p_source->>'lesson_id','urn:',''),'uuid:',''),'{}'),'-','');
  if char_length(v_hex)<>32 then return null; end if;
  for v_i in 1..32 loop
    v_char:=substr(v_hex,v_i,1);
    v_cp:=ascii(v_char);
    if v_cp>127 then
      foreach v_base in array v_decimal_bases loop
        if v_cp between v_base and v_base+9 then
          v_char:=chr(48+v_cp-v_base);
          exit;
        end if;
      end loop;
    end if;
    v_ascii:=v_ascii || v_char;
  end loop;
  v_hex:=btrim(v_ascii,U&'\0009\000A\000B\000C\000D\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000');
  if v_hex collate "C" !~ '^[+]?(0[xX]_?)?[0-9a-fA-F]+(_[0-9a-fA-F]+)*$' then
    return null;
  end if;
  if left(v_hex,1)='+' then v_hex:=substr(v_hex,2); end if;
  if left(v_hex,2) in ('0x','0X') then v_hex:=substr(v_hex,3); end if;
  v_hex:=replace(v_hex,'_','');
  return lpad(v_hex,32,'0')::uuid;
end $$;

create or replace function app.assessment_assert_question_structure(p_kind text,p_scope text,p_prompt text,p_options jsonb,p_correct jsonb)
returns void language plpgsql set search_path=pg_catalog,app as $$
declare v_option jsonb; v_key jsonb; v_seen integer[]:='{}'; v_index integer; v_n integer;
begin
  if p_scope is null or p_scope not in ('lesson','course','family')
     or p_kind is null or p_kind not in ('single','multi','boolean') or p_prompt is null or btrim(p_prompt,U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000')=''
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
      if jsonb_typeof(v_option)<>'string' or btrim(v_option #>> '{}',U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000')='' then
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
    v_lesson:=app.assessment_source_lesson_id(v_q.source_block_ref);
    if v_q.authored_by_authority::text<>'teacher' or v_lesson is null then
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
        on l.id=app.assessment_source_lesson_id(q.source_block_ref) where q.version_id=p_version_id and l.course_id=v_step.id and not l.retired;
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

create or replace function app.assessment_source_guard() returns trigger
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
        where v.assessment_id=a.id and app.assessment_source_lesson_id(q.source_block_ref) in(select id from app.lessons where course_id=(v_old->>'id')::uuid))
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

revoke all on function app.assessment_source_lesson_id(jsonb) from public,anon,authenticated,service_role;
revoke all on function app.assessment_assert_question_structure(text,text,text,jsonb,jsonb) from public,anon,authenticated,service_role;
revoke all on function app.assessment_assert_question_pair(uuid,boolean,boolean) from public,anon,authenticated,service_role;
revoke all on function app.assessment_assert_publication(uuid) from public,anon,authenticated,service_role;
revoke all on function app.assessment_source_guard() from public,anon,authenticated,service_role;
