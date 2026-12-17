do $$
begin
  alter type app.media_purpose add value if not exists 'teacher_identity_media';
exception
  when duplicate_object then null;
end $$;

create table if not exists app.teacher_identities (
  teacher_id uuid primary key
    references app.auth_subjects (user_id)
    on delete cascade,
  short_bio text not null default '',
  published boolean not null default false,
  created_at timestamptz not null default clock_timestamp(),
  updated_at timestamptz not null default clock_timestamp(),

  constraint teacher_identities_short_bio_length_check
    check (length(short_bio) <= 1000)
);

create table if not exists app.teacher_identity_blocks (
  id uuid primary key default gen_random_uuid(),
  teacher_id uuid not null
    references app.teacher_identities (teacher_id)
    on delete cascade,
  position integer not null,
  block_type text not null,
  title text,
  body text,
  caption text,
  media_asset_id uuid
    references app.media_assets (id)
    on delete restrict,
  created_at timestamptz not null default clock_timestamp(),
  updated_at timestamptz not null default clock_timestamp(),

  constraint teacher_identity_blocks_position_check
    check (position >= 1),
  constraint teacher_identity_blocks_type_check
    check (block_type in ('text', 'image', 'video', 'audio', 'pdf')),
  constraint teacher_identity_blocks_title_length_check
    check (title is null or length(title) <= 200),
  constraint teacher_identity_blocks_body_length_check
    check (body is null or length(body) <= 8000),
  constraint teacher_identity_blocks_caption_length_check
    check (caption is null or length(caption) <= 500),
  constraint teacher_identity_blocks_payload_check
    check (
      (
        block_type = 'text'
        and media_asset_id is null
        and body is not null
        and btrim(body) <> ''
      )
      or (
        block_type <> 'text'
        and media_asset_id is not null
      )
    ),
  constraint teacher_identity_blocks_teacher_position_key
    unique (teacher_id, position)
);

create index if not exists teacher_identity_blocks_teacher_position_idx
  on app.teacher_identity_blocks (teacher_id, position, id);

create index if not exists teacher_identity_blocks_media_asset_idx
  on app.teacher_identity_blocks (media_asset_id)
  where media_asset_id is not null;

create or replace function app.touch_teacher_identity_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

drop trigger if exists teacher_identities_touch_updated_at
  on app.teacher_identities;
create trigger teacher_identities_touch_updated_at
before update on app.teacher_identities
for each row
execute function app.touch_teacher_identity_updated_at();

drop trigger if exists teacher_identity_blocks_touch_updated_at
  on app.teacher_identity_blocks;
create trigger teacher_identity_blocks_touch_updated_at
before update on app.teacher_identity_blocks
for each row
execute function app.touch_teacher_identity_updated_at();

create or replace function app.enforce_teacher_identity_block_media_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_media_type app.media_type;
  v_purpose app.media_purpose;
  v_owner_user_id uuid;
  v_expected_media_type text;
begin
  if new.block_type = 'text' then
    return new;
  end if;

  select ma.media_type, ma.purpose, ma.owner_user_id
    into v_media_type, v_purpose, v_owner_user_id
    from app.media_assets as ma
   where ma.id = new.media_asset_id;

  if not found then
    raise exception 'teacher identity media asset % does not exist', new.media_asset_id;
  end if;

  if v_purpose::text <> 'teacher_identity_media' then
    raise exception 'teacher identity blocks require teacher_identity_media purpose';
  end if;

  if v_owner_user_id is distinct from new.teacher_id then
    raise exception 'teacher identity media must be owned by the teacher identity subject';
  end if;

  v_expected_media_type := case
    when new.block_type = 'pdf' then 'document'
    else new.block_type
  end;

  if v_media_type::text <> v_expected_media_type then
    raise exception 'teacher identity block media_type mismatch';
  end if;

  return new;
end;
$$;

drop trigger if exists teacher_identity_block_media_contract
  on app.teacher_identity_blocks;
create trigger teacher_identity_block_media_contract
before insert or update of block_type, media_asset_id, teacher_id
on app.teacher_identity_blocks
for each row
execute function app.enforce_teacher_identity_block_media_contract();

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
  and ma.purpose::text = 'teacher_identity_media';

alter view app.runtime_media set (security_invoker = true);

comment on table app.teacher_identities is
  'Teacher Identity V1 public trust surface state. Separate from app.profiles and not course, lesson, review, rating, or marketing fallback authority.';

comment on table app.teacher_identity_blocks is
  'Ordered Teacher Identity content blocks. Public projections must not expose block ids, media ids, placement ids, storage paths, signed URLs, lesson content, or exercise content.';

comment on column app.teacher_identities.published is
  'Backend-owned publication flag for anonymous-safe Teacher Identity public projection.';

comment on column app.teacher_identity_blocks.media_asset_id is
  'Internal Teacher Identity media binding. Public projections may emit resolved media only, never this id.';

comment on view app.runtime_media is
  'Canonical media runtime projection for lesson media, course covers, home-player audio, profile media, and published Teacher Identity media. Storage paths are internal runtime coordinates only.';
