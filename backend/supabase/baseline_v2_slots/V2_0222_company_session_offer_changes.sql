create table app.company_session_offer_changes (
    revision_id uuid primary key references app.dpp_session_revisions(id),
    replacement_id uuid unique references app.dpp_session_revisions(id),
    command_digest text,
    changed_at timestamptz not null default clock_timestamp(),
    check (revision_id <> replacement_id),
    check ((replacement_id is null and command_digest is null) or
           (replacement_id is not null and command_digest is not null and command_digest ~ '^[0-9a-f]{64}$'))
);
alter table app.company_session_offer_changes enable row level security;
revoke all on app.company_session_offer_changes from public,anon,authenticated,service_role;

create function app.company_session_guard_offer_change() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare performer uuid;
begin
    select s.provider_subject_id into strict performer from app.dpp_session_revisions v
      join app.dpp_practice_sessions s on s.id=v.session_id
      where v.id=new.revision_id and v.mode='aveli_ab' and s.origin='aveli_ab'
        and app.company_session_performer_allowed(s.provider_subject_id);
    if new.replacement_id is not null and not exists (
        select from app.dpp_session_revisions v join app.dpp_practice_sessions s on s.id=v.session_id
        where v.id=new.replacement_id and s.provider_subject_id=performer and v.mode='aveli_ab'
          and s.origin='aveli_ab' and not exists (select from app.company_session_offer_changes c where c.revision_id=v.id)
    ) then raise exception 'invalid_company_offer_replacement'; end if;
    return new;
end $$;
create trigger company_offer_change_guard before insert on app.company_session_offer_changes
    for each row execute function app.company_session_guard_offer_change();
create trigger company_offer_change_retain before update or delete on app.company_session_offer_changes
    for each row execute function app.dpp_immutable();
