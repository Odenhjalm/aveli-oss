alter table app.special_offers
  add column if not exists offer_class text not null default 'teacher_authored',
  add column if not exists course_group_id uuid,
  add column if not exists generation_ordinal integer;

do $$
begin
  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_offer_class_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_offer_class_check
      check (offer_class in ('teacher_authored', 'intro_transition'));
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_class_family_scope_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_class_family_scope_check
      check (
        (
          offer_class = 'teacher_authored'
          and course_group_id is null
          and generation_ordinal is null
        )
        or (
          offer_class = 'intro_transition'
          and course_group_id is not null
          and generation_ordinal is not null
        )
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_generation_ordinal_positive_check'
  ) then
    alter table app.special_offers
      add constraint special_offers_generation_ordinal_positive_check
      check (
        generation_ordinal is null
        or generation_ordinal >= 1
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offers'::regclass
       and conname = 'special_offers_course_group_id_fkey'
  ) then
    alter table app.special_offers
      add constraint special_offers_course_group_id_fkey
      foreign key (course_group_id) references app.course_families (id);
  end if;
end $$;

do $$
declare
  v_unclassified bigint;
begin
  select count(*)
    into v_unclassified
    from app.special_offers as so
   where so.offer_class is null
      or so.offer_class not in ('teacher_authored', 'intro_transition');

  if v_unclassified > 0 then
    raise exception
      'slot 0138 backfill left % special offer rows unclassified', v_unclassified;
  end if;
end $$;

drop index if exists app.special_offers_one_active_sellable_per_teacher_idx;

create unique index if not exists special_offers_one_active_sellable_per_teacher_idx
  on app.special_offers (teacher_id)
  where offer_class = 'teacher_authored'
    and lifecycle_status = 'active'
    and sellable is true;

create unique index if not exists special_offers_one_living_intro_transition_per_family_idx
  on app.special_offers (course_group_id)
  where offer_class = 'intro_transition'
    and lifecycle_status <> 'archived';

create unique index if not exists special_offers_intro_transition_generation_key
  on app.special_offers (course_group_id, generation_ordinal)
  where offer_class = 'intro_transition';

create or replace function app.enforce_special_offer_class_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_family_teacher_id uuid;
  v_max_generation_ordinal integer;
begin
  if tg_op = 'UPDATE' then
    if old.offer_class is distinct from new.offer_class then
      raise exception
        'special offer class is immutable and must not be converted';
    end if;

    if old.course_group_id is distinct from new.course_group_id then
      raise exception
        'special offer course_group_id is immutable once set';
    end if;

    if old.generation_ordinal is distinct from new.generation_ordinal then
      raise exception
        'special offer generation_ordinal is immutable once set';
    end if;

    if new.offer_class = 'intro_transition'
       and old.lifecycle_status = 'archived'
       and new.lifecycle_status is distinct from 'archived' then
      raise exception
        'archived intro transition generations cannot be revived; a successor is a new row';
    end if;
  end if;

  if new.offer_class = 'intro_transition' then
    select cf.teacher_id
      into v_family_teacher_id
      from app.course_families as cf
     where cf.id = new.course_group_id
     for key share;

    if not found then
      raise exception
        'intro transition offer requires an existing course family %',
        new.course_group_id;
    end if;

    if v_family_teacher_id is distinct from new.teacher_id then
      raise exception
        'intro transition offer requires family and offer ownership alignment';
    end if;

    if tg_op = 'INSERT' then
      select coalesce(max(so.generation_ordinal), 0)
        into v_max_generation_ordinal
        from app.special_offers as so
       where so.offer_class = 'intro_transition'
         and so.course_group_id = new.course_group_id;

      if new.generation_ordinal is distinct from v_max_generation_ordinal + 1 then
        raise exception
          'intro transition generation ordinal for family % must be %, not %',
          new.course_group_id,
          v_max_generation_ordinal + 1,
          new.generation_ordinal;
      end if;
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists special_offers_class_contract
  on app.special_offers;

create trigger special_offers_class_contract
before insert or update
on app.special_offers
for each row
execute function app.enforce_special_offer_class_contract();
