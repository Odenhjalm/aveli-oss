create table app.company_session_breaks (
    id uuid primary key,
    performer_user_id uuid not null references app.auth_subjects(user_id),
    starts_at timestamptz not null,
    ends_at timestamptz not null check (ends_at > starts_at),
    withdrawn_at timestamptz,
    exclude using gist (performer_user_id with =, tstzrange(starts_at, ends_at, '[)') with &&)
        where (withdrawn_at is null)
);
alter table app.company_session_breaks enable row level security;
revoke all on app.company_session_breaks from public, anon, authenticated, service_role;

create function app.company_session_guard_break() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
begin
    perform app.dpp_lock_subjects(array[new.performer_user_id]);
    if not app.company_session_performer_allowed(new.performer_user_id) then
        raise exception 'company_break_performer_ineligible';
    end if;
    if tg_op = 'UPDATE' then
        if old.withdrawn_at is not null or new.withdrawn_at is null
           or (to_jsonb(old) - 'withdrawn_at') <> (to_jsonb(new) - 'withdrawn_at') then
            raise exception 'company_break_immutable';
        end if;
    else
        if new.withdrawn_at is not null then raise exception 'company_break_invalid'; end if;
        if exists (
            select from app.dpp_participant_time_claims c
            join app.dpp_reservations r on r.id = c.reservation_id
            join app.dpp_practice_slots sl on sl.id = r.slot_id
            join app.dpp_session_revisions v on v.id = sl.session_revision_id
            where v.mode = 'aveli_ab' and r.provider_subject_id = new.performer_user_id
              and c.subject_id = new.performer_user_id and c.active
              and (app.company_session_holds_time(r.id) or r.expires_at > clock_timestamp())
              and tstzrange(c.starts_at, c.ends_at, '[)') && tstzrange(new.starts_at, new.ends_at, '[)')
        ) then
            raise exception using errcode = '23P01', message = 'company_break_reserved';
        end if;
    end if;
    return new;
end $$;
create trigger company_break_guard before insert or update on app.company_session_breaks
    for each row execute function app.company_session_guard_break();
create trigger company_break_retain before delete on app.company_session_breaks
    for each row execute function app.dpp_immutable();

create function app.company_session_reservation_outside_break() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
begin
    if exists (
        select from app.dpp_practice_slots sl join app.dpp_session_revisions v on v.id = sl.session_revision_id
        where sl.id = new.slot_id and v.mode = 'aveli_ab'
    ) then
        perform app.dpp_lock_subjects(array[new.provider_subject_id, new.recipient_subject_id]);
        if exists (
            select from app.company_session_breaks b
            where b.performer_user_id = new.provider_subject_id and b.withdrawn_at is null
              and tstzrange(b.starts_at, b.ends_at, '[)') && tstzrange(new.starts_at, new.ends_at, '[)')
        ) then
            raise exception using errcode = '23P01', message = 'company_session_during_break';
        end if;
    end if;
    return new;
end $$;
create trigger company_reservation_outside_break before insert on app.dpp_reservations
    for each row execute function app.company_session_reservation_outside_break();
revoke all on function app.company_session_guard_break(), app.company_session_reservation_outside_break()
    from public, anon, authenticated, service_role;
