alter table app.dpp_session_revisions add column company_notice_minutes integer not null default 60
    check (company_notice_minutes between 60 and 59999 and (mode='aveli_ab' or company_notice_minutes=60));

create table app.company_session_availability (
    id uuid primary key default gen_random_uuid(),
    revision_id uuid not null references app.dpp_session_revisions(id),
    starts_at timestamptz not null,
    ends_at timestamptz not null check (ends_at>starts_at),
    withdrawn_at timestamptz,
    unique (id,revision_id),
    exclude using gist (revision_id with =, tstzrange(starts_at,ends_at,'[)') with &&)
        where (withdrawn_at is null)
);
alter table app.company_session_availability enable row level security;
revoke all on app.company_session_availability from public,anon,authenticated,service_role;

alter table app.dpp_practice_slots add column company_availability_id uuid,
    add foreign key (company_availability_id,session_revision_id)
        references app.company_session_availability(id,revision_id);
create unique index company_window_slot_start on app.dpp_practice_slots(company_availability_id,starts_at)
    where company_availability_id is not null;

create function app.company_guard_availability() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare minutes integer;
begin
    if tg_op='UPDATE' then
        if old.withdrawn_at is not null or new.withdrawn_at is null or
           (to_jsonb(old)-'withdrawn_at')<>(to_jsonb(new)-'withdrawn_at') then
            raise exception 'company_availability_immutable';
        end if;
    else
        select v.duration_minutes into strict minutes from app.dpp_session_revisions v
          join app.dpp_practice_sessions s on s.id=v.session_id
          where v.id=new.revision_id and s.origin='aveli_ab' and v.mode='aveli_ab'
            and app.company_session_performer_allowed(s.provider_subject_id);
        if new.ends_at-new.starts_at < make_interval(mins=>minutes) then
            raise exception 'company_availability_too_short';
        end if;
    end if;
    return new;
end $$;
create trigger company_availability_guard before insert or update on app.company_session_availability
    for each row execute function app.company_guard_availability();
create trigger company_availability_retain before delete on app.company_session_availability
    for each row execute function app.dpp_immutable();
