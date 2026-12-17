create table if not exists app.lesson_exercises (
  id uuid not null default gen_random_uuid(),
  lesson_id uuid not null,
  exercise_title text not null,
  position integer not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint lesson_exercises_pkey primary key (id),
  constraint lesson_exercises_lesson_id_fkey
    foreign key (lesson_id) references app.lessons (id) on delete cascade,
  constraint lesson_exercises_lesson_id_position_key unique (lesson_id, position),
  constraint lesson_exercises_position_check check (position >= 1),
  constraint lesson_exercises_exercise_title_not_blank_check
    check (btrim(exercise_title) <> '')
);

create index if not exists lesson_exercises_lesson_id_idx
  on app.lesson_exercises (lesson_id);

comment on table app.lesson_exercises is
  'Canonical nested exercise structure under one top-level lesson. Exercise rows never affect app.lessons.position.';

comment on column app.lesson_exercises.position is
  'Lesson-local exercise order. This is independent from top-level lesson numbering.';

create table if not exists app.lesson_exercise_contents (
  exercise_id uuid not null,
  content_document jsonb not null default
    '{"schema_version":"lesson_document_v1","blocks":[]}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint lesson_exercise_contents_pkey primary key (exercise_id),
  constraint lesson_exercise_contents_exercise_id_fkey
    foreign key (exercise_id) references app.lesson_exercises (id) on delete cascade
);

comment on table app.lesson_exercise_contents is
  'Canonical nested exercise content table. It mirrors lesson document storage without reusing app.lesson_contents.';

comment on column app.lesson_exercise_contents.content_document is
  'Canonical rebuilt-editor exercise document body. The required schema_version is lesson_document_v1.';

create table if not exists app.lesson_exercise_drip_offsets (
  exercise_id uuid not null,
  unlock_offset_days integer not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint lesson_exercise_drip_offsets_pkey primary key (exercise_id),
  constraint lesson_exercise_drip_offsets_exercise_id_fkey
    foreign key (exercise_id) references app.lesson_exercises (id) on delete cascade,
  constraint lesson_exercise_drip_offsets_unlock_offset_days_check
    check (unlock_offset_days >= 0)
);

comment on table app.lesson_exercise_drip_offsets is
  'Canonical parent-relative exercise unlock offsets. Exactly one row is required for every exercise by commit time.';

comment on column app.lesson_exercise_drip_offsets.unlock_offset_days is
  'Whole-day offset from the parent lesson unlock instant. Parent locked always means exercise locked.';

create table if not exists app.lesson_exercise_media (
  id uuid not null default gen_random_uuid(),
  exercise_id uuid not null,
  media_asset_id uuid not null,
  position integer not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint lesson_exercise_media_pkey primary key (id),
  constraint lesson_exercise_media_exercise_id_fkey
    foreign key (exercise_id) references app.lesson_exercises (id) on delete cascade,
  constraint lesson_exercise_media_media_asset_id_fkey
    foreign key (media_asset_id) references app.media_assets (id),
  constraint lesson_exercise_media_exercise_id_position_key unique (exercise_id, position),
  constraint lesson_exercise_media_position_check check (position >= 1)
);

create index if not exists lesson_exercise_media_exercise_id_idx
  on app.lesson_exercise_media (exercise_id);

create index if not exists lesson_exercise_media_media_asset_id_idx
  on app.lesson_exercise_media (media_asset_id);

comment on table app.lesson_exercise_media is
  'Reserved exercise-owned media placement authority. Writes are disabled until the dedicated exercise media ownership contract is completed.';

comment on column app.lesson_exercise_media.position is
  'Exercise-local media placement order. Reserved while exercise media remains disabled.';

create or replace function app.touch_lesson_exercise_substrate_row()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_op = 'INSERT' then
    new.created_at := coalesce(new.created_at, clock_timestamp());
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create or replace function app.lesson_exercise_lesson_course_id(
  p_lesson_id uuid
)
returns uuid
language sql
stable
set search_path = pg_catalog, app
as $$
  select l.course_id
  from app.lessons as l
  where l.id = p_lesson_id;
$$;

create or replace function app.lesson_exercise_course_id(
  p_exercise_id uuid
)
returns uuid
language sql
stable
set search_path = pg_catalog, app
as $$
  select l.course_id
  from app.lesson_exercises as e
  join app.lessons as l
    on l.id = e.lesson_id
  where e.id = p_exercise_id;
$$;

create or replace function app.lesson_exercise_schedule_is_locked(
  p_course_id uuid
)
returns boolean
language sql
stable
set search_path = pg_catalog, app
as $$
  select exists (
    select 1
    from app.course_enrollments
    where course_id = p_course_id
  );
$$;

comment on function app.lesson_exercise_schedule_is_locked(uuid) is
  'Returns true once any enrollment exists for the course. Exercise create/delete/reorder/timing edits are forbidden after that point.';

create or replace function app.enforce_lesson_exercise_schedule_lock()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_old_course_id uuid;
  v_new_course_id uuid;
begin
  if tg_table_name = 'lesson_exercises' then
    if tg_op = 'INSERT' then
      v_new_course_id := app.lesson_exercise_lesson_course_id(new.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_new_course_id;
      end if;

      return new;
    end if;

    if tg_op = 'DELETE' then
      v_old_course_id := app.lesson_exercise_lesson_course_id(old.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_old_course_id;
      end if;

      return old;
    end if;

    if new.lesson_id is distinct from old.lesson_id
       or new.position is distinct from old.position then
      v_old_course_id := app.lesson_exercise_lesson_course_id(old.lesson_id);
      v_new_course_id := app.lesson_exercise_lesson_course_id(new.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_old_course_id;
      end if;

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_new_course_id;
      end if;
    end if;

    return new;
  end if;

  if tg_table_name = 'lesson_exercise_drip_offsets' then
    if tg_op = 'INSERT' then
      v_new_course_id := app.lesson_exercise_course_id(new.exercise_id);

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_new_course_id;
      end if;

      return new;
    end if;

    if tg_op = 'DELETE' then
      v_old_course_id := app.lesson_exercise_course_id(old.exercise_id);

      if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
        raise exception
          'exercise schedule-affecting edits are locked after first enrollment for course %',
          v_old_course_id;
      end if;

      return old;
    end if;

    v_old_course_id := app.lesson_exercise_course_id(old.exercise_id);
    v_new_course_id := app.lesson_exercise_course_id(new.exercise_id);

    if app.lesson_exercise_schedule_is_locked(v_old_course_id) then
      raise exception
        'exercise schedule-affecting edits are locked after first enrollment for course %',
        v_old_course_id;
    end if;

    if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
      raise exception
        'exercise schedule-affecting edits are locked after first enrollment for course %',
        v_new_course_id;
    end if;

    return new;
  end if;

  return case
    when tg_op = 'DELETE' then old
    else new
  end;
end;
$$;

create or replace function app.enforce_lesson_exercise_required_drip_offset()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_table_name = 'lesson_exercises' then
    if tg_op <> 'DELETE'
       and exists (
         select 1
         from app.lesson_exercises as e
         where e.id = new.id
       )
       and not exists (
         select 1
         from app.lesson_exercise_drip_offsets as offsets
         where offsets.exercise_id = new.id
       ) then
      raise exception 'lesson exercise % requires one drip offset row', new.id;
    end if;

    return null;
  end if;

  if tg_table_name = 'lesson_exercise_drip_offsets' then
    if tg_op = 'UPDATE'
       and old.exercise_id is distinct from new.exercise_id
       and exists (
         select 1
         from app.lesson_exercises as e
         where e.id = old.exercise_id
       )
       and not exists (
         select 1
         from app.lesson_exercise_drip_offsets as offsets
         where offsets.exercise_id = old.exercise_id
       ) then
      raise exception 'lesson exercise % requires one drip offset row', old.exercise_id;
    end if;

    if tg_op <> 'DELETE'
       and exists (
         select 1
         from app.lesson_exercises as e
         where e.id = new.exercise_id
       )
       and not exists (
         select 1
         from app.lesson_exercise_drip_offsets as offsets
         where offsets.exercise_id = new.exercise_id
       ) then
      raise exception 'lesson exercise % requires one drip offset row', new.exercise_id;
    end if;

    if tg_op = 'DELETE'
       and exists (
         select 1
         from app.lesson_exercises as e
         where e.id = old.exercise_id
       )
       and not exists (
         select 1
         from app.lesson_exercise_drip_offsets as offsets
         where offsets.exercise_id = old.exercise_id
       ) then
      raise exception 'lesson exercise % requires one drip offset row', old.exercise_id;
    end if;

    return null;
  end if;

  return null;
end;
$$;

create or replace function app.reject_lesson_exercise_media_mutation_until_enabled()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'lesson exercise media is disabled until exercise media ownership contract is complete'
    using errcode = 'object_not_in_prerequisite_state';
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercises'
      and tg.tgname = 'lesson_exercises_touch_timestamps'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercises_touch_timestamps
      before insert or update
      on app.lesson_exercises
      for each row
      execute function app.touch_lesson_exercise_substrate_row()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercise_contents'
      and tg.tgname = 'lesson_exercise_contents_touch_timestamps'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercise_contents_touch_timestamps
      before insert or update
      on app.lesson_exercise_contents
      for each row
      execute function app.touch_lesson_exercise_substrate_row()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercise_drip_offsets'
      and tg.tgname = 'lesson_exercise_drip_offsets_touch_timestamps'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercise_drip_offsets_touch_timestamps
      before insert or update
      on app.lesson_exercise_drip_offsets
      for each row
      execute function app.touch_lesson_exercise_substrate_row()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercise_media'
      and tg.tgname = 'lesson_exercise_media_touch_timestamps'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercise_media_touch_timestamps
      before insert or update
      on app.lesson_exercise_media
      for each row
      execute function app.touch_lesson_exercise_substrate_row()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercises'
      and tg.tgname = 'lesson_exercises_schedule_lock'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercises_schedule_lock
      before insert or update or delete
      on app.lesson_exercises
      for each row
      execute function app.enforce_lesson_exercise_schedule_lock()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercise_drip_offsets'
      and tg.tgname = 'lesson_exercise_drip_offsets_schedule_lock'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercise_drip_offsets_schedule_lock
      before insert or update or delete
      on app.lesson_exercise_drip_offsets
      for each row
      execute function app.enforce_lesson_exercise_schedule_lock()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercises'
      and tg.tgname = 'lesson_exercises_required_drip_offset'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create constraint trigger lesson_exercises_required_drip_offset
      after insert or update
      on app.lesson_exercises
      deferrable initially deferred
      for each row
      execute function app.enforce_lesson_exercise_required_drip_offset()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercise_drip_offsets'
      and tg.tgname = 'lesson_exercise_drip_offsets_required_row'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create constraint trigger lesson_exercise_drip_offsets_required_row
      after insert or update or delete
      on app.lesson_exercise_drip_offsets
      deferrable initially deferred
      for each row
      execute function app.enforce_lesson_exercise_required_drip_offset()
    $sql$;
  end if;
end;
$$;

do $$
begin
  if not exists (
    select 1
    from pg_trigger as tg
    join pg_class as cls
      on cls.oid = tg.tgrelid
    join pg_namespace as n
      on n.oid = cls.relnamespace
    where n.nspname = 'app'
      and cls.relname = 'lesson_exercise_media'
      and tg.tgname = 'lesson_exercise_media_disabled'
      and not tg.tgisinternal
  ) then
    execute $sql$
      create trigger lesson_exercise_media_disabled
      before insert or update or delete
      on app.lesson_exercise_media
      for each row
      execute function app.reject_lesson_exercise_media_mutation_until_enabled()
    $sql$;
  end if;
end;
$$;
