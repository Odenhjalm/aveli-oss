alter table app.classrooms
  add column if not exists course_group_id uuid;

update app.classrooms as classroom_row
   set course_group_id = course_row.course_group_id
  from app.courses as course_row
 where classroom_row.course_id = course_row.id
   and classroom_row.course_group_id is null;

do $$
declare
  v_unmapped_classroom_id uuid;
begin
  select classroom_row.id
    into v_unmapped_classroom_id
    from app.classrooms as classroom_row
   where classroom_row.course_group_id is null
   limit 1;

  if v_unmapped_classroom_id is not null then
    raise exception
      'classroom % cannot be aligned to a Course Family',
      v_unmapped_classroom_id;
  end if;
end;
$$;

do $$
declare
  v_conflicting_course_group_id uuid;
begin
  select classroom_row.course_group_id
    into v_conflicting_course_group_id
    from app.classrooms as classroom_row
   where classroom_row.lifecycle_status in ('draft', 'active')
   group by classroom_row.course_group_id
  having count(*) > 1
   limit 1;

  if v_conflicting_course_group_id is not null then
    raise exception
      'Course Family % has multiple current classrooms',
      v_conflicting_course_group_id;
  end if;
end;
$$;

alter table app.classrooms
  alter column course_group_id set not null,
  alter column course_id drop not null;

do $$
begin
  if exists (
    select 1
      from pg_constraint
     where conname = 'classrooms_course_group_id_fkey'
       and conrelid = 'app.classrooms'::regclass
  ) then
    return;
  end if;

  alter table app.classrooms
    add constraint classrooms_course_group_id_fkey
      foreign key (course_group_id)
      references app.course_families (id)
      on delete restrict;
end;
$$;

do $$
begin
  if exists (
    select 1
      from pg_constraint
     where conname = 'classrooms_lesson_requires_course_id_check'
       and conrelid = 'app.classrooms'::regclass
  ) then
    return;
  end if;

  alter table app.classrooms
    add constraint classrooms_lesson_requires_course_id_check
      check (lesson_id is null or course_id is not null);
end;
$$;

create unique index if not exists classrooms_current_course_group_id_key
  on app.classrooms (course_group_id)
  where lifecycle_status in ('draft', 'active');

create index if not exists classrooms_course_group_status_idx
  on app.classrooms (
    course_group_id,
    lifecycle_status,
    updated_at desc,
    id desc
  );

create or replace function app.enforce_classrooms_course_family_match()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_course_group_id uuid;
begin
  if new.course_group_id is null then
    raise exception 'classroom course_group_id is required';
  end if;

  if new.course_id is null then
    return new;
  end if;

  select course_row.course_group_id
    into v_course_group_id
    from app.courses as course_row
   where course_row.id = new.course_id;

  if v_course_group_id is null then
    raise exception 'classroom course_id must reference an existing course';
  end if;

  if v_course_group_id is distinct from new.course_group_id then
    raise exception
      'classroom course_id must belong to classroom course_group_id';
  end if;

  return new;
end;
$$;

drop trigger if exists classrooms_course_family_match
  on app.classrooms;

create trigger classrooms_course_family_match
before insert or update of course_group_id, course_id
on app.classrooms
for each row
execute function app.enforce_classrooms_course_family_match();

comment on table app.classrooms is
  'Canonical Course Family Classroom identity substrate. One current classroom represents one Course Family home. Historical course_id and lesson_id references are compatibility pointers only and do not make course, lesson, provider, chat, media, notification, progression, completion, or frontend truth part of classroom identity.';

comment on column app.classrooms.course_group_id is
  'Canonical Course Family Classroom identity. The classroom is the Course Family home. This value is not a course, lesson, provider, enrollment, progression, completion, media, notification, or frontend identity.';

comment on column app.classrooms.course_id is
  'Optional legacy compatibility course pointer. When present it must belong to course_group_id. It is not canonical Classroom identity and must not make the Classroom a Course subtype.';

comment on column app.classrooms.lesson_id is
  'Optional legacy compatibility lesson pointer. When supplied, it must belong to course_id. It is not canonical Classroom identity and must not make the Classroom a Lesson subtype.';
