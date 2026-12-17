create or replace function app.enforce_custom_drip_lesson_structure_lock()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_safe_authority text;
  v_safe_course_id uuid;
  v_safe_lesson_id uuid;
  v_reorder_authority text;
  v_reorder_course_id uuid;
begin
  v_safe_authority := coalesce(
    current_setting('app.safe_removal_authority', true),
    ''
  );
  v_reorder_authority := coalesce(
    current_setting('app.lesson_reorder_authority', true),
    ''
  );

  begin
    v_safe_course_id := nullif(current_setting('app.safe_removal_course_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_course_id := null;
  end;
  begin
    v_safe_lesson_id := nullif(current_setting('app.safe_removal_lesson_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_safe_lesson_id := null;
  end;
  begin
    v_reorder_course_id := nullif(current_setting('app.lesson_reorder_course_id', true), '')::uuid;
  exception when invalid_text_representation then
    v_reorder_course_id := null;
  end;

  if tg_op = 'INSERT' then
    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = new.course_id
    )
    and app.course_custom_drip_schedule_is_locked(new.course_id) then
      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        new.course_id;
    end if;

    return new;
  end if;

  if tg_op = 'DELETE' then
    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = old.course_id
    )
    and app.course_custom_drip_schedule_is_locked(old.course_id) then
      if v_safe_authority = 'phase_2a_deferred_hard_delete'
         and v_safe_course_id = old.course_id
         and v_safe_lesson_id = old.id
         and old.retired = true then
        return old;
      end if;

      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        old.course_id;
    end if;

    return old;
  end if;

  if new.course_id is distinct from old.course_id
     or new.position is distinct from old.position then
    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = old.course_id
    )
    and app.course_custom_drip_schedule_is_locked(old.course_id) then
      if new.course_id is not distinct from old.course_id
         and new.position is distinct from old.position
         and v_reorder_authority = 'whole_course_existing_lesson_reorder'
         and v_reorder_course_id = old.course_id then
        return new;
      end if;

      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        old.course_id;
    end if;

    if exists (
      select 1
      from app.course_custom_drip_configs
      where course_id = new.course_id
    )
    and app.course_custom_drip_schedule_is_locked(new.course_id) then
      if new.course_id is not distinct from old.course_id
         and new.position is distinct from old.position
         and v_reorder_authority = 'whole_course_existing_lesson_reorder'
         and v_reorder_course_id = new.course_id then
        return new;
      end if;

      raise exception
        'custom drip schedule-affecting edits are locked after first enrollment for course %',
        new.course_id;
    end if;
  end if;

  return new;
end;
$$;

comment on function app.enforce_custom_drip_lesson_structure_lock() is
  'Blocks custom-drip lesson insert/delete/course moves after enrollment. Allows active-course position updates only inside backend-authorized whole-course existing-lesson reorder transactions; custom drip offsets remain attached to lesson_id.';
