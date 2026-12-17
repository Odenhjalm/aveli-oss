alter table app.dpp_booking_money_events drop constraint dpp_booking_money_events_kind_check;
alter table app.dpp_booking_money_events add constraint dpp_booking_money_events_kind_check check (kind in (
  'buyer_confirmed','buyer_cancelled','seller_cancelled','seller_not_held','buyer_withdrew',
  'objection_opened','objection_withdrawn','objection_upheld','objection_rejected',
  'objection_escalated','objection_auto_refund','objection_superseded','blocked_case_decision',
  'error_recovery','early_start_requested'));
alter table app.dpp_refund_requests drop constraint dpp_refund_requests_basis_check;
alter table app.dpp_refund_requests add constraint dpp_refund_requests_basis_check check (basis in (
  'buyer_cancelled','seller_cancelled','seller_not_held','buyer_withdrew','objection_upheld','objection_auto_refund',
  'blocked_case_decision','error_recovery'));
alter table app.dpp_transfer_reversals drop constraint dpp_transfer_reversals_basis_check;
alter table app.dpp_transfer_reversals add constraint dpp_transfer_reversals_basis_check
 check (basis in ('objection_upheld','objection_auto_refund','buyer_withdrew','dispute_lost','error_recovery'));

do $journal$
declare
 fn text := pg_get_functiondef('app.dpp_guard_booking_money_event()'::regprocedure);
 prior_buyer constant text := $p$'buyer_confirmed','buyer_cancelled','buyer_withdrew','objection_opened','objection_withdrawn')$p$;
 revised_buyer constant text := $p$'buyer_confirmed','buyer_cancelled','buyer_withdrew','objection_opened','objection_withdrawn','early_start_requested')$p$;
 prior_party constant text := $p$('objection_upheld','objection_rejected','blocked_case_decision')$p$;
 revised_party constant text := $p$('objection_upheld','objection_rejected','blocked_case_decision','error_recovery')$p$;
begin
 if length(fn)-length(replace(fn,prior_buyer,''))<>length(prior_buyer)
    or length(fn)-length(replace(fn,prior_party,''))<>length(prior_party) then
  raise exception 'unexpected booking money journal guard predecessor';
 end if;
 execute replace(replace(fn,prior_buyer,revised_buyer),prior_party,revised_party);
end;
$journal$;

create or replace function app.dpp_guard_after_transfer() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 verified boolean;
 paid_at timestamptz;
 kind text;
begin
 if not exists(select from app.dpp_seller_transfers where booking_id = new.booking_id) then
  return new;
 end if;
 select exists(select from app.dpp_transfer_attempts where booking_id = new.booking_id and outcome = 'created') into verified;
 select c.verified_at into strict paid_at from app.dpp_paid_booking b join app.dpp_verified_charge c using (reservation_id)
  where b.id = new.booking_id;
 kind := coalesce(to_jsonb(new)->>'basis', to_jsonb(new)->>'kind');
 if kind = 'buyer_withdrew' then
  return new;
 end if;
 if not verified or kind not in ('objection_opened','objection_withdrawn','objection_upheld','objection_rejected',
                                 'objection_escalated','objection_auto_refund','error_recovery') then
  raise exception 'dpp_booking_money_transfer_requested';
 end if;
 if tg_table_name = 'dpp_booking_money_events' and kind = 'objection_opened'
    and (to_jsonb(new)->>'recorded_at')::timestamptz > paid_at + interval '54 days' then
  raise exception 'dpp_booking_money_objection_window_closed';
 end if;
 return new;
end $$;

create function app.dpp_guard_early_start() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 s record;
begin
 if new.kind not in ('early_start_requested','buyer_withdrew') then
  return new;
 end if;
 select p.start_at, p.end_at into strict s from app.dpp_paid_booking b join app.dpp_price_snapshot p using (reservation_id)
  where b.id = new.booking_id;
 if new.kind = 'early_start_requested' and new.recorded_at >= s.start_at then
  raise exception 'dpp_booking_money_early_start_too_late';
 end if;
 if new.kind = 'buyer_withdrew' and new.recorded_at >= s.end_at and exists(select from app.dpp_booking_money_events
     where booking_id = new.booking_id and kind = 'early_start_requested') then
  raise exception 'dpp_booking_money_withdrawal_ended_by_early_start';
 end if;
 return new;
end $$;
create trigger dpp_early_start_guard before insert on app.dpp_booking_money_events
 for each row execute function app.dpp_guard_early_start();

create table app.dpp_error_recoveries (
 booking_id uuid primary key references app.dpp_paid_booking(id),
 event_id uuid not null unique references app.dpp_booking_money_events(id),
 reason text not null check (reason in ('duplicate_payment','wrong_amount','wrong_booking','operator_error')),
 decided_at timestamptz not null default clock_timestamp()
);

create function app.dpp_guard_error_recovery() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if not exists(select from app.dpp_booking_money_events e where e.id = new.event_id and e.booking_id = new.booking_id
     and e.kind = 'error_recovery') then
  raise exception 'dpp_error_recovery_event_mismatch';
 end if;
 return new;
end $$;
create trigger dpp_error_recovery_guard before insert on app.dpp_error_recoveries
 for each row execute function app.dpp_guard_error_recovery();

create function app.dpp_guard_refund_after_dispute() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
            where d.booking_id = new.booking_id and o.outcome = 'lost') then
  raise exception 'dpp_refund_after_lost_dispute';
 end if;
 return new;
end $$;
create trigger dpp_refund_request_after_dispute before insert on app.dpp_refund_requests
 for each row execute function app.dpp_guard_refund_after_dispute();

do $partial$
declare
 fn text := pg_get_functiondef('app.dpp_guard_seller_transfer()'::regprocedure);
 prior constant text := $p$new.amount_ore <> basis.seller_ore$p$;
 revised constant text := $p$new.amount_ore <> basis.seller_ore - coalesce((select floor(0.8 * o.credited_ore)::bigint
      from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
     where d.booking_id = new.booking_id and o.outcome = 'lost'), 0)$p$;
begin
 if length(fn)-length(replace(fn,prior,''))<>length(prior) then
  raise exception 'unexpected seller transfer guard predecessor';
 end if;
 execute replace(fn,prior,revised);
end;
$partial$;

create or replace function app.dpp_guard_transfer_dispute() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_session_disputes d left join app.dpp_dispute_outcomes o using (dispute_ref)
            join app.dpp_paid_booking b on b.id = d.booking_id join app.dpp_price_snapshot s on s.reservation_id = b.reservation_id
            where d.booking_id = new.booking_id
              and (o.dispute_ref is null or (o.outcome = 'lost' and o.credited_ore >= s.gross_ore))) then
  raise exception 'dpp_seller_transfer_dispute';
 end if;
 return new;
end $$;

create or replace function app.dpp_guard_transfer_reversal() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 t record;
 lost bigint;
begin
 select tr.amount_ore into t from app.dpp_seller_transfers tr join app.dpp_transfer_attempts a
     on a.booking_id = tr.booking_id and a.outcome = 'created'
  where tr.booking_id = new.booking_id and a.provider_ref = new.transfer_ref;
 if t.amount_ore is null then
  raise exception 'dpp_transfer_reversal_basis_mismatch';
 end if;
 if new.basis = 'dispute_lost' then
  select o.credited_ore into lost from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
   where d.booking_id = new.booking_id and o.outcome = 'lost';
  if lost is null or new.amount_ore <> least(t.amount_ore, floor(0.8 * lost)::bigint) then
   raise exception 'dpp_transfer_reversal_without_lost_dispute';
  end if;
 else
  if new.amount_ore <> t.amount_ore then
   raise exception 'dpp_transfer_reversal_basis_mismatch';
  end if;
  if not exists(select from app.dpp_refund_requests where booking_id = new.booking_id and basis = new.basis) then
   raise exception 'dpp_transfer_reversal_without_refund';
  end if;
 end if;
 return new;
end $$;

do $hour$
declare
 fn text := pg_get_functiondef('app.dpp_guard_reservation()'::regprocedure);
 prior constant text := $p$       and not exists(select from app.dpp_refund_requests q where q.booking_id=b.id))$p$;
 revised constant text := $p$       and not exists(select from app.dpp_refund_requests q where q.booking_id=b.id)
       and not exists(select from app.dpp_session_disputes hd join app.dpp_dispute_outcomes ho using (dispute_ref)
                       join app.dpp_price_snapshot hs on hs.reservation_id=b.reservation_id
                      where hd.booking_id=b.id and ho.outcome='lost' and ho.credited_ore>=hs.gross_ore))$p$;
begin
 if length(fn)-length(replace(fn,prior,''))<>length(prior) then
  raise exception 'unexpected reservation guard predecessor';
 end if;
 execute replace(fn,prior,revised);
end;
$hour$;

create trigger dpp_error_recoveries_immutable before update or delete on app.dpp_error_recoveries for each row execute function app.dpp_pc_immutable();
alter table app.dpp_error_recoveries enable row level security;
revoke all on app.dpp_error_recoveries from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_early_start(), app.dpp_guard_error_recovery(), app.dpp_guard_refund_after_dispute()
 from public, anon, authenticated, service_role;
