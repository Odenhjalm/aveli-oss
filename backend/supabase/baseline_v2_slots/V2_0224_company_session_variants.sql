alter table app.dpp_session_revisions add column company_variant_root uuid references app.dpp_session_revisions(id),
    add check (company_variant_root is null or (mode='aveli_ab' and company_variant_root<>id));
create unique index company_variant_duration on app.dpp_session_revisions(company_variant_root,duration_minutes)
    where company_variant_root is not null;

create function app.company_check_variant_root() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
    if new.company_variant_root is not null and not exists (
        select from app.dpp_session_revisions v
          join app.dpp_practice_sessions parent on parent.id=v.session_id
          join app.dpp_practice_sessions child on child.id=new.session_id
         where v.id=new.company_variant_root and v.company_variant_root is null
           and v.duration_minutes<new.duration_minutes and v.mode='aveli_ab'
           and parent.origin='aveli_ab' and child.origin='aveli_ab'
           and parent.provider_subject_id=child.provider_subject_id
    ) then raise exception 'invalid_company_variant_root'; end if;
    return new;
end $$;
create trigger company_variant_root_guard before insert on app.dpp_session_revisions
    for each row when (new.company_variant_root is not null) execute function app.company_check_variant_root();

alter table app.company_session_availability add column start_minutes smallint[],
    add check (start_minutes is null or (coalesce(array_ndims(start_minutes),1)=1 and
        array_position(start_minutes,null) is null and 0<=all(start_minutes) and 1440>all(start_minutes)));
