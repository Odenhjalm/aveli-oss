alter table app.dpp_practice_sessions drop constraint dpp_practice_sessions_origin_check;
alter table app.dpp_practice_sessions add constraint dpp_practice_sessions_origin_check
  check (origin in ('qualification','teacher','pro'));
alter table app.dpp_practice_sessions drop constraint dpp_practice_sessions_origin_chain;
alter table app.dpp_practice_sessions add constraint dpp_practice_sessions_origin_chain check (
  (origin='qualification' and family_id is not null and round_id is not null and pin_id is not null)
  or (origin='teacher' and family_id is null and round_id is null and pin_id is null)
  or (origin='pro' and family_id is not null and round_id is null and pin_id is null));

create or replace function app.dpp_guard_teacher_session() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if new.origin='teacher' then
  perform app.dpp_lock_subjects(array[new.provider_subject_id]);
  if not exists(select from app.auth_subjects where user_id=new.provider_subject_id and role='teacher' and deletion_state='active') then
   raise exception 'dpp_teacher_session_requires_active_teacher';
  end if;
 end if;
 if new.origin='pro' then
  perform app.dpp_lock_subjects(array[new.provider_subject_id]);
  if not exists(select from app.auth_subjects where user_id=new.provider_subject_id and deletion_state='active')
     or not exists(select from app.pro_family_rights r join app.credentials c on c.id=r.credential_id
                   where r.user_id=new.provider_subject_id and r.course_family_id=new.family_id
                     and r.ended_at is null and c.status='active') then
   raise exception 'dpp_pro_session_requires_live_family_right';
  end if;
 end if;
 return new;
end $$;

do $pro_sessions$
declare
 chain text := pg_get_functiondef('app.dpp_validate_core_chain()'::regprocedure);
 chain_prior constant text := $p$  if s.origin='teacher' then$p$;
 chain_revised constant text := $p$  if s.origin in ('teacher','pro') then$p$;
 snap text := pg_get_functiondef('app.dpp_check_snapshot()'::regprocedure);
 snap_prior constant text := $p$and (s.origin<>'teacher' or rev.price_ore=new.gross_ore)$p$;
 snap_revised constant text := $p$and (s.origin not in ('teacher','pro') or rev.price_ore=new.gross_ore)$p$;
begin
 if length(chain)-length(replace(chain,chain_prior,''))<>length(chain_prior) then
  raise exception 'unexpected core chain predecessor';
 end if;
 if length(snap)-length(replace(snap,snap_prior,''))<>length(snap_prior) then
  raise exception 'unexpected snapshot guard predecessor';
 end if;
 execute replace(chain,chain_prior,chain_revised);
 execute replace(snap,snap_prior,snap_revised);
end;
$pro_sessions$;
