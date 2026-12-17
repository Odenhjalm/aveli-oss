create or replace function app.current_subject_has_enrollment_lesson_access(
  p_lesson_id uuid,
  p_media_asset_id uuid default null
)
returns boolean
language plpgsql
stable
security definer
set search_path = pg_catalog, app
as $$
declare
  v_subject_claim text;
  v_subject_user_id uuid;
begin
  v_subject_claim := nullif(
    pg_catalog.current_setting('request.jwt.claim.sub', true),
    ''
  );

  if v_subject_claim is null then
    return false;
  end if;

  if v_subject_claim !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
    return false;
  end if;

  v_subject_user_id := v_subject_claim::uuid;

  if (p_lesson_id is null and p_media_asset_id is null)
     or (p_lesson_id is not null and p_media_asset_id is not null) then
    return false;
  end if;

  return exists (
    select 1
    from app.enrollment_lesson_access as ela
    join app.lessons as l
      on l.id = ela.lesson_id
     and l.course_id = ela.course_id
    join app.course_enrollments as ce
      on ce.user_id = ela.user_id
     and ce.course_id = ela.course_id
    join app.courses as c
      on c.id = ela.course_id
    left join app.lesson_media as lm
      on p_media_asset_id is not null
     and lm.lesson_id = l.id
     and lm.media_asset_id = p_media_asset_id
    left join app.media_assets as ma
      on p_media_asset_id is not null
     and ma.id = p_media_asset_id
    where ela.user_id = v_subject_user_id
      and (
        (
          p_lesson_id is not null
          and l.id = p_lesson_id
        )
        or (
          p_media_asset_id is not null
          and lm.id is not null
          and ma.id is not null
          and ma.purpose = 'lesson_media'::app.media_purpose
        )
      )
      and c.required_enrollment_source is not null
      and (
        ce.source = c.required_enrollment_source
        or (
          c.required_enrollment_source = 'purchase'::app.course_enrollment_source
          and ce.source in (
            'invitation'::app.course_enrollment_source,
            'teacher_manual_grant'::app.course_enrollment_source
          )
        )
      )
  );
end;
$$;

revoke all on function app.current_subject_has_enrollment_lesson_access(
  uuid,
  uuid
) from public, anon, authenticated;
grant execute on function app.current_subject_has_enrollment_lesson_access(
  uuid,
  uuid
) to authenticated;

comment on function app.current_subject_has_enrollment_lesson_access(
  uuid,
  uuid
) is
  'Phase 2 Direct Access Grant RLS helper. Returns whether the current request subject has identity-based app.enrollment_lesson_access for a lesson or lesson-media asset, with teacher_manual_grant accepted only as purchase-equivalent provenance for purchase-classified courses.';
