create table app.enrollment_repair_identities (
  enrollment_id uuid primary key,
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict,
  course_id uuid not null references app.courses(id) on delete restrict,
  recorded_at timestamptz not null default now(),
  unique(enrollment_id,user_id,course_id)
);

insert into app.enrollment_repair_identities(enrollment_id,user_id,course_id)
select enrollment_id,user_id,course_id from app.enrollment_lesson_access_repair_events
union
select enrollment_id,user_id,course_id from app.no_drip_late_added_lesson_access_repair_events;

create function app.capture_enrollment_repair_identity()
returns trigger language plpgsql security definer
set search_path = pg_catalog, app
as $$
begin
  perform 1 from app.course_enrollments
    where id=new.enrollment_id and user_id=new.user_id and course_id=new.course_id
    for key share;
  if not found then
    raise exception 'repair history requires the exact live enrollment identity';
  end if;
  insert into app.enrollment_repair_identities(enrollment_id,user_id,course_id)
    values(new.enrollment_id,new.user_id,new.course_id)
    on conflict(enrollment_id) do nothing;
  return new;
end;
$$;
revoke all on function app.capture_enrollment_repair_identity() from public,anon,authenticated,service_role;

create trigger enrollment_repair_identity_capture
before insert on app.enrollment_lesson_access_repair_events
for each row execute function app.capture_enrollment_repair_identity();
create trigger no_drip_repair_identity_capture
before insert on app.no_drip_late_added_lesson_access_repair_events
for each row execute function app.capture_enrollment_repair_identity();

alter table app.enrollment_lesson_access_repair_events
  drop constraint elare_enrollment_fkey,
  drop constraint elare_enrollment_identity_fkey,
  add constraint elare_retained_identity_fkey foreign key(enrollment_id,user_id,course_id)
    references app.enrollment_repair_identities(enrollment_id,user_id,course_id) on delete restrict on update restrict;
alter table app.no_drip_late_added_lesson_access_repair_events
  drop constraint ndlalare_enrollment_fkey,
  drop constraint ndlalare_enrollment_identity_fkey,
  add constraint ndlalare_retained_identity_fkey foreign key(enrollment_id,user_id,course_id)
    references app.enrollment_repair_identities(enrollment_id,user_id,course_id) on delete restrict on update restrict;

create trigger enrollment_repair_identities_append_only
before update or delete on app.enrollment_repair_identities
for each row execute function app.prevent_enrollment_lesson_access_repair_event_mutation();
alter table app.enrollment_repair_identities enable row level security;
revoke all on table app.enrollment_repair_identities from public,anon,authenticated,service_role;
grant select on table app.enrollment_repair_identities to service_role;
