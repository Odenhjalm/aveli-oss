alter table app.dpp_booking_money_events drop constraint dpp_booking_money_events_kind_check;
alter table app.dpp_booking_money_events add constraint dpp_booking_money_events_kind_check check (kind in (
  'buyer_confirmed','buyer_cancelled','seller_cancelled','seller_not_held','buyer_withdrew',
  'objection_opened','objection_withdrawn','objection_upheld','objection_rejected',
  'objection_escalated','objection_auto_refund','objection_superseded','blocked_case_decision'));
alter table app.dpp_refund_requests drop constraint dpp_refund_requests_basis_check;
alter table app.dpp_refund_requests add constraint dpp_refund_requests_basis_check check (basis in (
  'buyer_cancelled','seller_cancelled','seller_not_held','buyer_withdrew','objection_upheld','objection_auto_refund',
  'blocked_case_decision'));

do $journal$
declare
 fn text := pg_get_functiondef('app.dpp_guard_booking_money_event()'::regprocedure);
 prior_final constant text := $p$ if new.kind = 'objection_opened' and exists(select from app.dpp_booking_money_events
    where booking_id = new.booking_id and kind = 'buyer_confirmed') then$p$;
 revised_final constant text := $p$ if new.kind = 'objection_opened' and exists(select from app.dpp_booking_money_events
    where booking_id = new.booking_id and kind = 'buyer_confirmed')
    and not exists(select from app.dpp_transfer_attempts where booking_id = new.booking_id and outcome = 'created') then$p$;
 prior_party constant text := $p$ if new.kind in ('objection_upheld','objection_rejected') and new.actor in (basis.buyer, basis.seller) then$p$;
 revised_party constant text := $p$ if new.kind in ('objection_upheld','objection_rejected','blocked_case_decision') and new.actor in (basis.buyer, basis.seller) then$p$;
begin
 if length(fn)-length(replace(fn,prior_final,''))<>length(prior_final)
    or length(fn)-length(replace(fn,prior_party,''))<>length(prior_party) then
  raise exception 'unexpected booking money journal guard predecessor';
 end if;
 execute replace(replace(fn,prior_final,revised_final),prior_party,revised_party);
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
                                 'objection_escalated','objection_auto_refund') then
  raise exception 'dpp_booking_money_transfer_requested';
 end if;
 if tg_table_name = 'dpp_booking_money_events' and kind = 'objection_opened'
    and (to_jsonb(new)->>'recorded_at')::timestamptz > paid_at + interval '54 days' then
  raise exception 'dpp_booking_money_objection_window_closed';
 end if;
 return new;
end $$;

create table app.dpp_blocked_release_cases (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_paid_booking(id),
 ground text not null check (ground = 'blocked_release'),
 opened_at timestamptz not null default clock_timestamp()
);
create index dpp_blocked_release_cases_booking_idx on app.dpp_blocked_release_cases(booking_id, opened_at);

create table app.dpp_blocked_case_closures (
 case_id uuid primary key references app.dpp_blocked_release_cases(id),
 kind text not null check (kind in ('decided','superseded')),
 decision_event_id uuid unique references app.dpp_booking_money_events(id),
 closed_at timestamptz not null default clock_timestamp(),
 check ((kind = 'decided') = (decision_event_id is not null))
);

create function app.dpp_guard_blocked_case() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 perform 1 from app.dpp_paid_booking where id = new.booking_id for update;
 if exists(select from app.dpp_blocked_release_cases c where c.booking_id = new.booking_id
     and not exists(select from app.dpp_blocked_case_closures x where x.case_id = c.id)) then
  raise exception 'dpp_blocked_case_already_open';
 end if;
 if exists(select from app.dpp_blocked_release_cases c join app.dpp_blocked_case_closures x on x.case_id = c.id
     where c.booking_id = new.booking_id and x.kind = 'decided')
    or exists(select from app.dpp_seller_transfers where booking_id = new.booking_id)
    or exists(select from app.dpp_refund_requests where booking_id = new.booking_id) then
  raise exception 'dpp_blocked_case_not_waiting';
 end if;
 return new;
end $$;
create trigger dpp_blocked_case_guard before insert on app.dpp_blocked_release_cases
 for each row execute function app.dpp_guard_blocked_case();

create function app.dpp_guard_blocked_closure() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 booking uuid;
begin
 select booking_id into strict booking from app.dpp_blocked_release_cases where id = new.case_id for update;
 if new.kind = 'decided' and not exists(select from app.dpp_booking_money_events e where e.id = new.decision_event_id
     and e.booking_id = booking and e.kind = 'blocked_case_decision') then
  raise exception 'dpp_blocked_case_decision_mismatch';
 end if;
 return new;
end $$;
create trigger dpp_blocked_closure_guard before insert on app.dpp_blocked_case_closures
 for each row execute function app.dpp_guard_blocked_closure();

create function app.dpp_guard_blocked_decision_event() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if new.kind <> 'blocked_case_decision' then
  return new;
 end if;
 if new.actor is null or not exists(select from app.dpp_blocked_release_cases c where c.booking_id = new.booking_id
     and not exists(select from app.dpp_blocked_case_closures x where x.case_id = c.id))
    or exists(select from app.dpp_seller_transfers where booking_id = new.booking_id) then
  raise exception 'dpp_blocked_case_not_open';
 end if;
 return new;
end $$;
create trigger dpp_blocked_decision_event_guard before insert on app.dpp_booking_money_events
 for each row execute function app.dpp_guard_blocked_decision_event();

create table app.dpp_transfer_reversals (
 booking_id uuid primary key references app.dpp_seller_transfers(booking_id),
 transfer_ref text not null check (transfer_ref ~ '^tr_[A-Za-z0-9]+$'),
 amount_ore bigint not null check (amount_ore > 0),
 basis text not null check (basis in ('objection_upheld','objection_auto_refund','buyer_withdrew')),
 idempotency_key text not null unique check (idempotency_key = 'dpp-reversal-' || booking_id::text),
 requested_at timestamptz not null default clock_timestamp()
);

create function app.dpp_guard_transfer_reversal() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if not exists(select from app.dpp_seller_transfers t join app.dpp_transfer_attempts a
       on a.booking_id = t.booking_id and a.outcome = 'created'
     where t.booking_id = new.booking_id and a.provider_ref = new.transfer_ref and t.amount_ore = new.amount_ore) then
  raise exception 'dpp_transfer_reversal_basis_mismatch';
 end if;
 if not exists(select from app.dpp_refund_requests where booking_id = new.booking_id and basis = new.basis) then
  raise exception 'dpp_transfer_reversal_without_refund';
 end if;
 return new;
end $$;
create trigger dpp_transfer_reversal_guard before insert on app.dpp_transfer_reversals
 for each row execute function app.dpp_guard_transfer_reversal();

create table app.dpp_reversal_attempts (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_transfer_reversals(booking_id),
 attempt_no integer not null check (attempt_no > 0),
 attempted_at timestamptz not null default clock_timestamp(),
 outcome text not null check (outcome in ('created','failed','insufficient_funds','unknown')),
 provider_ref text check (provider_ref is null or provider_ref ~ '^trr_[A-Za-z0-9]+$'),
 unique (booking_id, attempt_no),
 check ((outcome = 'created') = (provider_ref is not null))
);
create unique index dpp_reversal_attempts_one_created_idx on app.dpp_reversal_attempts(booking_id) where outcome = 'created';

create function app.dpp_guard_reversal_attempt() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 perform 1 from app.dpp_transfer_reversals where booking_id = new.booking_id for update;
 if exists(select from app.dpp_reversal_attempts where booking_id = new.booking_id and outcome = 'created') then
  raise exception 'dpp_reversal_already_created';
 end if;
 if new.attempt_no <> coalesce((select max(attempt_no) from app.dpp_reversal_attempts where booking_id = new.booking_id), 0) + 1 then
  raise exception 'dpp_reversal_attempt_out_of_order';
 end if;
 return new;
end $$;
create trigger dpp_reversal_attempt_guard before insert on app.dpp_reversal_attempts
 for each row execute function app.dpp_guard_reversal_attempt();

create table app.dpp_money_rerun_signals (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_paid_booking(id),
 operation text not null check (operation in ('transfer','refund','reversal')),
 action_ref text not null check (char_length(btrim(action_ref)) between 1 and 200),
 actor uuid not null references app.auth_subjects(user_id),
 command_id uuid not null unique,
 recorded_at timestamptz not null default clock_timestamp()
);
create index dpp_money_rerun_signals_booking_idx on app.dpp_money_rerun_signals(booking_id, operation, recorded_at);

create function app.dpp_guard_rerun_signal() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if not ((new.operation = 'transfer' and exists(select from app.dpp_seller_transfers where booking_id = new.booking_id))
      or (new.operation = 'refund' and exists(select from app.dpp_refund_requests where booking_id = new.booking_id))
      or (new.operation = 'reversal' and exists(select from app.dpp_transfer_reversals where booking_id = new.booking_id))) then
  raise exception 'dpp_rerun_without_operation';
 end if;
 return new;
end $$;
create trigger dpp_rerun_signal_guard before insert on app.dpp_money_rerun_signals
 for each row execute function app.dpp_guard_rerun_signal();

create table app.dpp_seller_payout_observations (
 id uuid primary key default gen_random_uuid(),
 binding_id uuid not null,
 seller uuid not null,
 status text not null check (status in ('none','paid','failed','unknown')),
 payout_ref text check (payout_ref is null or payout_ref ~ '^po_[A-Za-z0-9]+$'),
 amount_ore bigint check (amount_ore is null or amount_ore > 0),
 arrived_on date,
 read_at timestamptz not null default clock_timestamp(),
 foreign key (binding_id, seller) references app.connect_account_bindings(id, user_id),
 check ((status in ('paid','failed')) = (payout_ref is not null)),
 check ((payout_ref is null) = (amount_ore is null)),
 check (arrived_on is null or status = 'paid')
);
create index dpp_seller_payout_observations_seller_idx on app.dpp_seller_payout_observations(seller, read_at);

create trigger dpp_blocked_release_cases_immutable before update or delete on app.dpp_blocked_release_cases for each row execute function app.dpp_pc_immutable();
create trigger dpp_blocked_case_closures_immutable before update or delete on app.dpp_blocked_case_closures for each row execute function app.dpp_pc_immutable();
create trigger dpp_transfer_reversals_immutable before update or delete on app.dpp_transfer_reversals for each row execute function app.dpp_pc_immutable();
create trigger dpp_reversal_attempts_immutable before update or delete on app.dpp_reversal_attempts for each row execute function app.dpp_pc_immutable();
create trigger dpp_money_rerun_signals_immutable before update or delete on app.dpp_money_rerun_signals for each row execute function app.dpp_pc_immutable();
create trigger dpp_seller_payout_observations_immutable before update or delete on app.dpp_seller_payout_observations for each row execute function app.dpp_pc_immutable();
alter table app.dpp_blocked_release_cases enable row level security;
alter table app.dpp_blocked_case_closures enable row level security;
alter table app.dpp_transfer_reversals enable row level security;
alter table app.dpp_reversal_attempts enable row level security;
alter table app.dpp_money_rerun_signals enable row level security;
alter table app.dpp_seller_payout_observations enable row level security;
revoke all on app.dpp_blocked_release_cases, app.dpp_blocked_case_closures, app.dpp_transfer_reversals,
  app.dpp_reversal_attempts, app.dpp_money_rerun_signals, app.dpp_seller_payout_observations from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_blocked_case(), app.dpp_guard_blocked_closure(), app.dpp_guard_blocked_decision_event(),
  app.dpp_guard_transfer_reversal(), app.dpp_guard_reversal_attempt(), app.dpp_guard_rerun_signal()
 from public, anon, authenticated, service_role;
