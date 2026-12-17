create or replace function app.course_achievement_context(p_course_id uuid) returns jsonb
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
  v_applicable := c.visibility='public' and (c.source='purchase') is true and v.id is not null and v.retired is null
    and jsonb_array_length(v_lessons)>0;
  return jsonb_build_object('course_id',c.id,'course_family_id',c.course_group_id,'course_title',c.title,
    'family_name',c.family_name,'course_exists',true,'is_public',c.visibility='public','is_premium',(c.source='purchase') is true,
    'applicable',v_applicable,'family_version_id',v.id,'resolver_version',1,'lessons',v_lessons,'subtests',v_subtests);
end; $$;
