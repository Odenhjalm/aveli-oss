alter table app.classroom_schedules
  add column if not exists title text,
  add column if not exists description text;

do $$
begin
  if not exists (
    select 1
    from pg_constraint
    where conname = 'classroom_schedules_title_length_check'
      and conrelid = 'app.classroom_schedules'::regclass
  ) then
    alter table app.classroom_schedules
      add constraint classroom_schedules_title_length_check
      check (
        title is null
        or (
          char_length(btrim(title)) between 1 and 140
          and title = btrim(title)
        )
      );
  end if;

  if not exists (
    select 1
    from pg_constraint
    where conname = 'classroom_schedules_description_length_check'
      and conrelid = 'app.classroom_schedules'::regclass
  ) then
    alter table app.classroom_schedules
      add constraint classroom_schedules_description_length_check
      check (
        description is null
        or (
          char_length(btrim(description)) between 1 and 1200
          and description = btrim(description)
        )
      );
  end if;
end $$;

comment on column app.classroom_schedules.title is
  'Backend-owned teacher-facing title for the Classroom gathering. It is gathering metadata, not session identity, provider identity, or Live state.';

comment on column app.classroom_schedules.description is
  'Backend-owned teacher-facing description for the Classroom gathering. It is presentation metadata for Next Gathering and never provider or transport truth.';
