create table app.dpp_session_disputes (
 dispute_ref text primary key check (dispute_ref ~ '^(dp|du)_[A-Za-z0-9]+$'),
 booking_id uuid not null unique references app.dpp_paid_booking(id),
 charge_ref text not null check (charge_ref ~ '^(ch|py)_[A-Za-z0-9]+$'),
 amount_ore bigint not null check (amount_ore > 0),
 currency text not null check (currency = 'sek'),
 opened_at timestamptz not null,
 evidence_event text not null check (evidence_event ~ '^evt_[A-Za-z0-9]+$'),
 recorded_at timestamptz not null default clock_timestamp()
);

create function app.dpp_guard_session_dispute() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 basis record;
begin
 select c.charge_ref, s.gross_ore into strict basis
   from app.dpp_paid_booking b join app.dpp_verified_charge c using (reservation_id)
   join app.dpp_price_snapshot s on s.reservation_id = b.reservation_id
  where b.id = new.booking_id for update of b;
 if new.charge_ref <> basis.charge_ref or new.amount_ore > basis.gross_ore then
  raise exception 'dpp_session_dispute_basis_mismatch';
 end if;
 return new;
end $$;
create trigger dpp_session_dispute_guard before insert on app.dpp_session_disputes
 for each row execute function app.dpp_guard_session_dispute();

create table app.dpp_dispute_outcomes (
 dispute_ref text primary key references app.dpp_session_disputes(dispute_ref),
 outcome text not null check (outcome in ('won','lost')),
 credited_ore bigint not null check (credited_ore >= 0),
 closed_at timestamptz not null,
 evidence_event text not null check (evidence_event ~ '^evt_[A-Za-z0-9]+$'),
 recorded_at timestamptz not null default clock_timestamp(),
 check ((outcome = 'won') = (credited_ore = 0))
);

create function app.dpp_guard_dispute_outcome() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 d record;
begin
 select * into strict d from app.dpp_session_disputes where dispute_ref = new.dispute_ref for update;
 if new.credited_ore > d.amount_ore or new.closed_at < d.opened_at then
  raise exception 'dpp_dispute_outcome_mismatch';
 end if;
 return new;
end $$;
create trigger dpp_dispute_outcome_guard before insert on app.dpp_dispute_outcomes
 for each row execute function app.dpp_guard_dispute_outcome();

create function app.dpp_guard_transfer_dispute() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_session_disputes d left join app.dpp_dispute_outcomes o using (dispute_ref)
            where d.booking_id = new.booking_id and (o.dispute_ref is null or o.outcome = 'lost')) then
  raise exception 'dpp_seller_transfer_dispute';
 end if;
 return new;
end $$;
create trigger dpp_seller_transfer_dispute_guard before insert on app.dpp_seller_transfers
 for each row execute function app.dpp_guard_transfer_dispute();

create function app.dpp_guard_objection_dispute() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if new.kind = 'objection_opened' and exists(select from app.dpp_session_disputes d
     where d.booking_id = new.booking_id
       and not exists(select from app.dpp_dispute_outcomes o where o.dispute_ref = d.dispute_ref)) then
  raise exception 'dpp_booking_money_dispute_open';
 end if;
 return new;
end $$;
create trigger dpp_objection_dispute_guard before insert on app.dpp_booking_money_events
 for each row execute function app.dpp_guard_objection_dispute();

do $superseded$
declare
 fn text := pg_get_functiondef('app.dpp_guard_seller_transfer()'::regprocedure);
 prior constant text := $p$x.kind in ('objection_withdrawn','objection_rejected')$p$;
 revised constant text := $p$x.kind in ('objection_withdrawn','objection_rejected','objection_superseded')$p$;
begin
 if length(fn)-length(replace(fn,prior,''))<>length(prior) then
  raise exception 'unexpected seller transfer guard predecessor';
 end if;
 execute replace(fn,prior,revised);
end;
$superseded$;

alter table app.dpp_transfer_reversals drop constraint dpp_transfer_reversals_basis_check;
alter table app.dpp_transfer_reversals add constraint dpp_transfer_reversals_basis_check
 check (basis in ('objection_upheld','objection_auto_refund','buyer_withdrew','dispute_lost'));

create or replace function app.dpp_guard_transfer_reversal() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if not exists(select from app.dpp_seller_transfers t join app.dpp_transfer_attempts a
       on a.booking_id = t.booking_id and a.outcome = 'created'
     where t.booking_id = new.booking_id and a.provider_ref = new.transfer_ref and t.amount_ore = new.amount_ore) then
  raise exception 'dpp_transfer_reversal_basis_mismatch';
 end if;
 if new.basis = 'dispute_lost' then
  if not exists(select from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
       join app.dpp_paid_booking b on b.id = d.booking_id join app.dpp_price_snapshot s on s.reservation_id = b.reservation_id
      where d.booking_id = new.booking_id and o.outcome = 'lost' and o.credited_ore = s.gross_ore) then
   raise exception 'dpp_transfer_reversal_without_lost_dispute';
  end if;
 elsif not exists(select from app.dpp_refund_requests where booking_id = new.booking_id and basis = new.basis) then
  raise exception 'dpp_transfer_reversal_without_refund';
 end if;
 return new;
end $$;

create trigger dpp_session_disputes_immutable before update or delete on app.dpp_session_disputes for each row execute function app.dpp_pc_immutable();
create trigger dpp_dispute_outcomes_immutable before update or delete on app.dpp_dispute_outcomes for each row execute function app.dpp_pc_immutable();
alter table app.dpp_session_disputes enable row level security;
alter table app.dpp_dispute_outcomes enable row level security;
revoke all on app.dpp_session_disputes, app.dpp_dispute_outcomes from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_session_dispute(), app.dpp_guard_dispute_outcome(), app.dpp_guard_transfer_dispute(),
  app.dpp_guard_objection_dispute() from public, anon, authenticated, service_role;
