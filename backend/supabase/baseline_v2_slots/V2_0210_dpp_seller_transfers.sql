create table app.dpp_seller_transfers (
 booking_id uuid primary key references app.dpp_paid_booking(id),
 seller uuid not null references app.auth_subjects(user_id),
 binding_id uuid not null,
 destination text not null check (destination ~ '^acct_[A-Za-z0-9]+$'),
 amount_ore bigint not null check (amount_ore > 0),
 currency text not null check (currency = 'sek'),
 transfer_group text not null check (btrim(transfer_group) <> ''),
 source_transaction text not null check (source_transaction ~ '^(ch|py)_[A-Za-z0-9]+$'),
 release_ground text not null check (release_ground in ('confirmation','timer')),
 idempotency_key text not null unique check (idempotency_key = 'dpp-transfer-' || booking_id::text),
 requested_at timestamptz not null default clock_timestamp(),
 foreign key (binding_id, seller) references app.connect_account_bindings(id, user_id)
);

create table app.dpp_transfer_attempts (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_seller_transfers(booking_id),
 attempt_no integer not null check (attempt_no > 0),
 attempted_at timestamptz not null default clock_timestamp(),
 outcome text not null check (outcome in ('created','failed','unknown')),
 provider_ref text check (provider_ref is null or provider_ref ~ '^tr_[A-Za-z0-9]+$'),
 unique (booking_id, attempt_no),
 check ((outcome = 'created') = (provider_ref is not null))
);
create unique index dpp_transfer_attempts_one_created_idx on app.dpp_transfer_attempts(booking_id) where outcome = 'created';

create function app.dpp_guard_seller_transfer() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 basis record;
 due boolean;
begin
 select s.seller, s.seller_ore, s.end_at, s.mode, p.transfer_group, c.charge_ref into strict basis
   from app.dpp_paid_booking b
   join app.dpp_price_snapshot s on s.reservation_id = b.reservation_id
   join app.dpp_session_payment p on p.reservation_id = b.reservation_id and p.mode = s.mode
   join app.dpp_verified_charge c on c.reservation_id = b.reservation_id and c.mode = s.mode
  where b.id = new.booking_id for update of b;
 if new.seller is distinct from basis.seller or new.amount_ore <> basis.seller_ore
    or new.transfer_group <> basis.transfer_group or new.source_transaction <> basis.charge_ref then
  raise exception 'dpp_seller_transfer_basis_mismatch';
 end if;
 if not exists(select from app.connect_account_bindings g where g.id = new.binding_id and g.user_id = new.seller
     and g.provider_account_id = new.destination and g.mode = basis.mode and g.closed_at is null) then
  raise exception 'dpp_seller_transfer_binding_not_open';
 end if;
 if exists(select from app.dpp_refund_requests where booking_id = new.booking_id)
    or exists(select from app.dpp_booking_adjustment where booking_id = new.booking_id
               and event_kind in ('refund','entitlement_and_fee_cancelled')) then
  raise exception 'dpp_seller_transfer_refund_owed';
 end if;
 if exists(select from app.dpp_booking_money_events o where o.booking_id = new.booking_id and o.kind = 'objection_opened')
    and not exists(select from app.dpp_booking_money_events x where x.booking_id = new.booking_id
      and x.kind in ('objection_withdrawn','objection_rejected')) then
  raise exception 'dpp_seller_transfer_case_open';
 end if;
 select case new.release_ground
   when 'confirmation' then exists(select from app.dpp_booking_money_events where booking_id = new.booking_id and kind = 'buyer_confirmed')
   else new.requested_at >= basis.end_at + interval '72 hours' end
   into due;
 if not due then
  raise exception 'dpp_seller_transfer_release_not_due';
 end if;
 return new;
end $$;
create trigger dpp_seller_transfer_guard before insert on app.dpp_seller_transfers
 for each row execute function app.dpp_guard_seller_transfer();

create function app.dpp_guard_after_transfer() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_seller_transfers where booking_id = new.booking_id) then
  raise exception 'dpp_booking_money_transfer_requested';
 end if;
 return new;
end $$;
create trigger dpp_refund_request_after_transfer before insert on app.dpp_refund_requests
 for each row execute function app.dpp_guard_after_transfer();
create trigger dpp_booking_money_event_after_transfer before insert on app.dpp_booking_money_events
 for each row execute function app.dpp_guard_after_transfer();

create function app.dpp_guard_transfer_attempt() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 perform 1 from app.dpp_seller_transfers where booking_id = new.booking_id for update;
 if exists(select from app.dpp_transfer_attempts where booking_id = new.booking_id and outcome = 'created') then
  raise exception 'dpp_transfer_already_created';
 end if;
 if new.attempt_no <> coalesce((select max(attempt_no) from app.dpp_transfer_attempts where booking_id = new.booking_id), 0) + 1 then
  raise exception 'dpp_transfer_attempt_out_of_order';
 end if;
 return new;
end $$;
create trigger dpp_transfer_attempt_guard before insert on app.dpp_transfer_attempts
 for each row execute function app.dpp_guard_transfer_attempt();

create trigger dpp_seller_transfers_immutable before update or delete on app.dpp_seller_transfers for each row execute function app.dpp_pc_immutable();
create trigger dpp_transfer_attempts_immutable before update or delete on app.dpp_transfer_attempts for each row execute function app.dpp_pc_immutable();
alter table app.dpp_seller_transfers enable row level security;
alter table app.dpp_transfer_attempts enable row level security;
revoke all on app.dpp_seller_transfers, app.dpp_transfer_attempts from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_seller_transfer(), app.dpp_guard_after_transfer(), app.dpp_guard_transfer_attempt()
 from public, anon, authenticated, service_role;
