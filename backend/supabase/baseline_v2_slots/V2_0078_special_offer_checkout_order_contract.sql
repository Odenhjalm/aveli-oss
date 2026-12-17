alter type app.order_type
  add value if not exists 'special_offer';

alter table app.orders
  add column if not exists special_offer_id uuid;

do $$
begin
  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.orders'::regclass
       and conname = 'orders_special_offer_id_fkey'
  ) then
    alter table app.orders
      add constraint orders_special_offer_id_fkey
      foreign key (special_offer_id)
      references app.special_offers (id);
  end if;
end;
$$;

alter table app.orders
  drop constraint if exists orders_target_by_type_check;

alter table app.orders
  add constraint orders_target_by_type_check
  check (
    (
      order_type::text = 'one_off'
      and course_id is not null
      and bundle_id is null
      and special_offer_id is null
    )
    or (
      order_type::text = 'bundle'
      and bundle_id is not null
      and course_id is null
      and special_offer_id is null
    )
    or (
      order_type::text = 'subscription'
      and course_id is null
      and bundle_id is null
      and special_offer_id is null
    )
    or (
      order_type::text = 'special_offer'
      and special_offer_id is not null
      and course_id is null
      and bundle_id is null
    )
  );

create index if not exists orders_special_offer_id_idx
  on app.orders (special_offer_id)
  where special_offer_id is not null;

create table if not exists app.special_offer_order_courses (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references app.orders (id),
  special_offer_id uuid not null references app.special_offers (id),
  course_id uuid not null references app.courses (id),
  teacher_id uuid not null references app.auth_subjects (user_id),
  course_title text not null,
  position integer not null,
  special_offer_state_hash text not null,
  snapshot_signature text not null,
  created_at timestamptz not null default now(),
  constraint special_offer_order_courses_position_check
    check (position between 1 and 5),
  constraint special_offer_order_courses_title_not_blank_check
    check (btrim(course_title) <> ''),
  constraint special_offer_order_courses_state_hash_format_check
    check (special_offer_state_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_order_courses_snapshot_signature_format_check
    check (snapshot_signature ~ '^[0-9a-f]{64}$'),
  constraint special_offer_order_courses_order_course_key
    unique (order_id, course_id),
  constraint special_offer_order_courses_order_position_key
    unique (order_id, position)
);

comment on column app.orders.special_offer_id is
  'Special Offer checkout order target. This column is schema substrate only until checkout session creation, settlement, fulfillment, and refund handling are implemented; checkout_available remains false.';

comment on table app.special_offer_order_courses is
  'Immutable order-time snapshot of Special Offer course composition for future canonical Special Offer purchases. This table does not grant access and does not enable checkout availability.';

comment on column app.special_offer_order_courses.order_id is
  'Canonical order that owns the immutable Special Offer purchase snapshot.';

comment on column app.special_offer_order_courses.special_offer_id is
  'Special Offer copied from app.orders.special_offer_id at order time.';

comment on column app.special_offer_order_courses.course_id is
  'Course included in the purchased Special Offer at order time.';

comment on column app.special_offer_order_courses.teacher_id is
  'Teacher owner copied at order time; must match the Special Offer and course owner on insert.';

comment on column app.special_offer_order_courses.course_title is
  'Course title copied at order time for audit/debug context. Course access authority remains app.course_enrollments.';

comment on column app.special_offer_order_courses.position is
  'One-based contiguous order-time Special Offer course position.';

comment on column app.special_offer_order_courses.special_offer_state_hash is
  'Special Offer state hash captured at checkout-order snapshot time.';

comment on column app.special_offer_order_courses.snapshot_signature is
  'Backend-computed SHA-256 signature over the immutable Special Offer order course snapshot.';

create index if not exists special_offer_order_courses_order_id_idx
  on app.special_offer_order_courses (order_id);

create index if not exists special_offer_order_courses_special_offer_id_idx
  on app.special_offer_order_courses (special_offer_id);

create index if not exists special_offer_order_courses_course_id_idx
  on app.special_offer_order_courses (course_id);

create index if not exists special_offer_order_courses_teacher_id_idx
  on app.special_offer_order_courses (teacher_id);

create or replace function app.enforce_special_offer_order_courses_row_contract()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_order_type text;
  v_order_special_offer_id uuid;
  v_offer_teacher_id uuid;
  v_offer_state_hash text;
  v_course_teacher_id uuid;
begin
  if tg_op in ('UPDATE', 'DELETE') then
    raise exception 'special_offer_order_courses rows are immutable';
  end if;

  select o.order_type::text, o.special_offer_id
    into v_order_type, v_order_special_offer_id
  from app.orders o
  where o.id = new.order_id
  for key share;

  if not found then
    raise exception 'special_offer_order_courses.order_id % does not reference an existing order',
      new.order_id;
  end if;

  if v_order_type <> 'special_offer' then
    raise exception 'special_offer_order_courses.order_id % must reference a special_offer order',
      new.order_id;
  end if;

  if v_order_special_offer_id is distinct from new.special_offer_id then
    raise exception 'special_offer_order_courses.special_offer_id must match app.orders.special_offer_id';
  end if;

  select so.teacher_id, so.state_hash
    into v_offer_teacher_id, v_offer_state_hash
  from app.special_offers so
  where so.id = new.special_offer_id
  for key share;

  if not found then
    raise exception 'special_offer_order_courses.special_offer_id % does not reference an existing offer',
      new.special_offer_id;
  end if;

  select c.teacher_id
    into v_course_teacher_id
  from app.courses c
  where c.id = new.course_id
  for key share;

  if not found then
    raise exception 'special_offer_order_courses.course_id % does not reference an existing course',
      new.course_id;
  end if;

  if new.teacher_id is distinct from v_offer_teacher_id then
    raise exception 'special_offer_order_courses.teacher_id must match app.special_offers.teacher_id';
  end if;

  if new.teacher_id is distinct from v_course_teacher_id then
    raise exception 'special_offer_order_courses.teacher_id must match app.courses.teacher_id';
  end if;

  if new.special_offer_state_hash is distinct from v_offer_state_hash then
    raise exception 'special_offer_order_courses.special_offer_state_hash must match app.special_offers.state_hash at insertion time';
  end if;

  return new;
end;
$$;

drop trigger if exists special_offer_order_courses_row_contract
  on app.special_offer_order_courses;

create trigger special_offer_order_courses_row_contract
before insert or update or delete
on app.special_offer_order_courses
for each row
execute function app.enforce_special_offer_order_courses_row_contract();

create or replace function app.enforce_special_offer_order_courses_contiguous_positions()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  v_count integer;
  v_min_position integer;
  v_max_position integer;
  v_distinct_positions integer;
begin
  select count(*)::integer,
         min(position)::integer,
         max(position)::integer,
         count(distinct position)::integer
    into v_count, v_min_position, v_max_position, v_distinct_positions
  from app.special_offer_order_courses
  where order_id = new.order_id;

  if v_count = 0 then
    return null;
  end if;

  if v_min_position <> 1
     or v_max_position <> v_count
     or v_distinct_positions <> v_count then
    raise exception 'special_offer_order_courses positions must be contiguous from 1 for order %',
      new.order_id;
  end if;

  return null;
end;
$$;

drop trigger if exists special_offer_order_courses_contiguous_positions
  on app.special_offer_order_courses;

create constraint trigger special_offer_order_courses_contiguous_positions
after insert
on app.special_offer_order_courses
deferrable initially deferred
for each row
execute function app.enforce_special_offer_order_courses_contiguous_positions();
