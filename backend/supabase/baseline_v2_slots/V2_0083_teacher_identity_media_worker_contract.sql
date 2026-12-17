alter table app.media_assets
  drop constraint if exists media_assets_ready_canonical_format_matrix_check;

alter table app.media_assets
  add constraint media_assets_ready_canonical_format_matrix_check
  check (
    state <> 'ready'::app.media_state
    or (
      (
        media_type = 'audio'::app.media_type
        and playback_format = 'mp3'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media'
        )
        and playback_format in ('jpg', 'png')
      )
      or (
        media_type = 'video'::app.media_type
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media'
        )
        and playback_format = 'hls'
        and playback_object_path = ('media/' || id::text || '/playback/hls/index.m3u8')
      )
      or (
        media_type = 'document'::app.media_type
        and purpose::text in (
          'lesson_media',
          'lesson_exercise_media',
          'teacher_identity_media'
        )
        and playback_format = 'pdf'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose = 'course_cover'::app.media_purpose
        and playback_format = 'jpg'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose = 'profile_media'::app.media_purpose
        and playback_format = 'jpg'
      )
      or (
        media_type = 'image'::app.media_type
        and purpose::text in (
          'special_offer_composite_image',
          'special_offer_key_art_source'
        )
        and playback_format = 'jpg'
      )
    )
  );

comment on constraint media_assets_ready_canonical_format_matrix_check on app.media_assets is
  'Canonical ready playback-format matrix. Teacher Identity media is governed public trust media and may become ready only as image jpg/png, video hls, document pdf, or audio mp3.';

do $teacher_identity_media_worker_contract$
declare
  v_source text;
  v_modified text;
begin
  select pg_get_functiondef(
    'app.canonical_worker_transition_media_asset(uuid,app.media_state,text,text,text,timestamptz,text,timestamptz)'::regprocedure
  )
    into v_source;

  v_modified := replace(
    v_source,
    $$v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media')$$,
    $$v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media')$$
  );

  if v_modified = v_source then
    raise exception 'teacher identity media worker contract patch did not modify canonical worker function';
  end if;

  execute v_modified;
end $teacher_identity_media_worker_contract$;

comment on function app.canonical_worker_transition_media_asset(
  uuid,
  app.media_state,
  text,
  text,
  text,
  timestamptz,
  text,
  timestamptz
) is
  'Canonical worker authority for media lifecycle transitions. Lesson, exercise, and Teacher Identity video ready requires HLS; unsupported ready attempts become failed with unsupported_media_contract.';

create or replace view app.runtime_media
with (security_barrier = true)
as
select
  lm.id as lesson_media_id,
  l.id as lesson_id,
  l.course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.lesson_media as lm
join app.lessons as l
  on l.id = lm.lesson_id
join app.media_assets as ma
  on ma.id = lm.media_asset_id
where ma.purpose = 'lesson_media'::app.media_purpose
  and l.retired = false
  and (
    ma.media_type <> 'video'::app.media_type
    or (
      ma.state = 'ready'::app.media_state
      and ma.playback_format = 'hls'
      and ma.playback_object_path = ('media/' || ma.id::text || '/playback/hls/index.m3u8')
    )
  )

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  c.id as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.courses as c
join app.media_assets as ma
  on ma.id = c.cover_media_id
where ma.purpose = 'course_cover'::app.media_purpose

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  null::uuid as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.home_player_uploads as hpu
join app.media_assets as ma
  on ma.id = hpu.media_asset_id
where hpu.active = true
  and ma.purpose = 'home_player_audio'::app.media_purpose
  and ma.media_type = 'audio'::app.media_type

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  null::uuid as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.profile_media_placements as pmp
join app.media_assets as ma
  on ma.id = pmp.media_asset_id
where pmp.visibility = 'published'::app.profile_media_visibility
  and ma.purpose = 'profile_media'::app.media_purpose

union all

select
  null::uuid as lesson_media_id,
  null::uuid as lesson_id,
  null::uuid as course_id,
  ma.id as media_asset_id,
  ma.media_type,
  ma.playback_object_path,
  ma.playback_format,
  ma.state
from app.teacher_identity_blocks as tib
join app.teacher_identities as ti
  on ti.teacher_id = tib.teacher_id
join app.media_assets as ma
  on ma.id = tib.media_asset_id
where ti.published is true
  and tib.block_type <> 'text'
  and ma.purpose::text = 'teacher_identity_media'
  and ma.state = 'ready'::app.media_state
  and nullif(btrim(ma.playback_object_path), '') is not null;

alter view app.runtime_media set (security_invoker = true);

comment on view app.runtime_media is
  'Canonical media runtime projection for lesson media, course covers, home-player audio, profile media, and ready published Teacher Identity media. Storage paths are internal runtime coordinates only.';
