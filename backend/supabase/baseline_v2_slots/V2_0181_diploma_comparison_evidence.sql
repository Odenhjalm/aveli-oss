do $$
begin
  perform id from app.assessment_attempt_protocol_control where id=1 for update;
  if not found then raise exception 'sl33_protocol_control_missing'; end if;
  if exists(select 1 from app.assessment_review_heads where state in ('requested','approved')) then
    raise exception 'sl33_open_review_blocks_schema' using errcode='23514';
  end if;
end $$;

alter table app.assessment_generation_runs
  add column rephrase_rejected_count integer not null default 0
  constraint assessment_generation_rephrase_rejected_nonnegative check(rephrase_rejected_count >= 0);

create or replace function app.assessment_review_snapshot_v1(p_version_id uuid) returns jsonb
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
    'comparisons',coalesce((select jsonb_agg(jsonb_build_object('assessment_id',sa.id,'placement_status',sa.status,'version_id',sv.id,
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
