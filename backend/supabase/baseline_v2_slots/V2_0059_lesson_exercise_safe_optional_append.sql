create or replace function app.enforce_lesson_exercise_schedule_lock()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_context_authority text;
  v_context_course_id uuid;
  v_context_lesson_id uuid;
  v_context_exercise_id uuid;
  v_existing_offset_count integer;
  v_expected_position integer;
  v_new_course_id uuid;
  v_new_lesson_id uuid;
  v_old_course_id uuid;
begin
  v_context_authority := coalesce(
    current_setting('app.lesson_exercise_append_authority', true),
    ''
  );

  begin
    v_context_course_id := nullif(
      current_setting('app.lesson_exercise_append_course_id', true),
      ''
    )::uuid;
  exception
    when invalid_text_representation then
      v_context_course_id := null;
  end;

  begin
    v_context_lesson_id := nullif(
      current_setting('app.lesson_exercise_append_lesson_id', true),
      ''
    )::uuid;
  exception
    when invalid_text_representation then
      v_context_lesson_id := null;
  end;

  begin
    v_context_exercise_id := nullif(
      current_setting('app.lesson_exercise_append_exercise_id', true),
      ''
    )::uuid;
  exception
    when invalid_text_representation then
      v_context_exercise_id := null;
  end;

  if tg_table_name = 'lesson_exercises' then
    if tg_op = 'INSERT' then
      v_new_course_id := app.lesson_exercise_lesson_course_id(new.lesson_id);

      if app.lesson_exercise_schedule_is_locked(v_new_course_id) then
        select coalesce(max(e.position), 0) + 1
          into v_expected_position
          from app.lesson_exercises as e
         where e.lesson_id = new.lesson_id;

        if v_context_authority = 'phase_1c_safe_optional_additive_exercise_append'
           and v_context_course_id = v_new_course_id
           and v_context_lesson_id = new.lesson_id
           and v_context_exercise_id = new.id
           and new.position = v_expected_position then
          return new;
        end if;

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
        select e.lesson_id
          into v_new_lesson_id
          from app.lesson_exercises as e
         where e.id = new.exercise_id;

        select count(*)
          into v_existing_offset_count
          from app.lesson_exercise_drip_offsets as offsets
         where offsets.exercise_id = new.exercise_id;

        if v_context_authority = 'phase_1c_safe_optional_additive_exercise_append'
           and v_context_course_id = v_new_course_id
           and v_context_lesson_id = v_new_lesson_id
           and v_context_exercise_id = new.exercise_id
           and new.unlock_offset_days = 0
           and v_existing_offset_count = 0 then
          return new;
        end if;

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

comment on function app.enforce_lesson_exercise_schedule_lock() is
  'Blocks exercise schedule-affecting edits after enrollment except backend-authorized lesson-local tail appends with unlock_offset_days = 0.';
