alter table app.dpp_practice_sessions add column origin text not null default 'qualification'
  check (origin in ('qualification','teacher'));
alter table app.dpp_practice_sessions alter column family_id drop not null;
alter table app.dpp_practice_sessions alter column round_id drop not null;
alter table app.dpp_practice_sessions alter column pin_id drop not null;
alter table app.dpp_practice_sessions add constraint dpp_practice_sessions_origin_chain check (
  (origin='qualification' and family_id is not null and round_id is not null and pin_id is not null)
  or (origin='teacher' and family_id is null and round_id is null and pin_id is null));

alter table app.dpp_session_revisions add column price_ore bigint
  check (price_ore is null or (price_ore between 20000 and 2000000 and price_ore % 100 = 0));
alter table app.dpp_session_revisions alter column method_version_id drop not null;

create function app.dpp_guard_teacher_session() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if new.origin='teacher' then
  perform app.dpp_lock_subjects(array[new.provider_subject_id]);
  if not exists(select from app.auth_subjects where user_id=new.provider_subject_id and role='teacher' and deletion_state='active') then
   raise exception 'dpp_teacher_session_requires_active_teacher';
  end if;
 end if;
 return new;
end $$;
create trigger dpp_teacher_session_guard before insert on app.dpp_practice_sessions
 for each row execute function app.dpp_guard_teacher_session();
revoke all on function app.dpp_guard_teacher_session() from public,anon,authenticated,service_role;

do $teacher_sessions$
declare
 chain text := pg_get_functiondef('app.dpp_validate_core_chain()'::regprocedure);
 chain_prior constant text := $p$  select * into s from app.dpp_practice_sessions where id=new.session_id;
  select * into p from app.dpp_requirement_pins where id=s.pin_id;$p$;
 chain_revised constant text := $p$  select * into s from app.dpp_practice_sessions where id=new.session_id;
  if s.origin='teacher' then
   if new.mode<>'pro' or new.price_ore is null or new.method_version_id is not null then raise exception 'dpp_teacher_session_revision_invalid';end if;
   return new;
  end if;
  if new.price_ore is not null then raise exception 'dpp_price_only_for_teacher_sessions';end if;
  select * into p from app.dpp_requirement_pins where id=s.pin_id;$p$;
 resv text := pg_get_functiondef('app.dpp_guard_reservation()'::regprocedure);
 resv_prior constant text := $p$then raise exception 'dpp_reservation_slot_mismatch';end if;$p$;
 resv_revised constant text := $p$then raise exception 'dpp_reservation_slot_mismatch';end if;
  if exists(select from app.dpp_paid_booking b join app.dpp_price_snapshot s using(reservation_id)
     where (s.seller in (new.provider_subject_id,new.recipient_subject_id) or s.buyer in (new.provider_subject_id,new.recipient_subject_id))
       and tstzrange(s.start_at,s.end_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
       and not exists(select from app.dpp_booking_adjustment a where a.booking_id=b.id and a.event_kind='refund'))
  then raise exception 'dpp_reservation_time_already_booked';end if;$p$;
 snap text := pg_get_functiondef('app.dpp_check_snapshot()'::regprocedure);
 snap_prior constant text := $p$and (s.family_id,s.provider_subject_id,sl.starts_at,sl.ends_at)=(new.family_id,new.seller,new.start_at,new.end_at)$p$;
 snap_revised constant text := $p$and (s.family_id,s.provider_subject_id,sl.starts_at,sl.ends_at) is not distinct from (new.family_id,new.seller,new.start_at,new.end_at)
          and (s.origin<>'teacher' or rev.price_ore=new.gross_ore)$p$;
begin
 if length(chain)-length(replace(chain,chain_prior,''))<>length(chain_prior) then
  raise exception 'unexpected core chain predecessor';
 end if;
 if length(snap)-length(replace(snap,snap_prior,''))<>length(snap_prior) then
  raise exception 'unexpected snapshot guard predecessor';
 end if;
 if length(resv)-length(replace(resv,resv_prior,''))<>length(resv_prior) then
  raise exception 'unexpected reservation guard predecessor';
 end if;
 execute replace(chain,chain_prior,chain_revised);
 execute replace(resv,resv_prior,resv_revised);
 execute replace(snap,snap_prior,snap_revised);
end;
$teacher_sessions$;

alter table app.dpp_price_snapshot alter column family_id drop not null;
