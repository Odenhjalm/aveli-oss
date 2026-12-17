create table app.dpp_seller_debt_requests (
 booking_id uuid primary key references app.dpp_transfer_reversals(booking_id),
 seller uuid not null references app.auth_subjects(user_id),
 amount_ore bigint not null check (amount_ore > 0),
 requested_at timestamptz not null default clock_timestamp(),
 due_at timestamptz not null,
 check (due_at = requested_at + interval '30 days')
);
create index dpp_seller_debt_requests_seller_idx on app.dpp_seller_debt_requests(seller, due_at);

create function app.dpp_guard_debt_request() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 v record;
 owner uuid;
begin
 select * into strict v from app.dpp_transfer_reversals where booking_id = new.booking_id for update;
 select t.seller into strict owner from app.dpp_seller_transfers t where t.booking_id = new.booking_id;
 if exists(select from app.dpp_reversal_attempts where booking_id = new.booking_id and outcome = 'created')
    or exists(select from app.dpp_seller_debt_writeoffs where booking_id = new.booking_id)
    or coalesce((select outcome from app.dpp_reversal_attempts where booking_id = new.booking_id
                  order by attempt_no desc limit 1), '') <> 'insufficient_funds' then
  raise exception 'dpp_debt_request_no_open_debt';
 end if;
 if new.seller <> owner or new.amount_ore <> v.amount_ore then
  raise exception 'dpp_debt_request_basis_mismatch';
 end if;
 return new;
end $$;
create trigger dpp_debt_request_guard before insert on app.dpp_seller_debt_requests
 for each row execute function app.dpp_guard_debt_request();

create function app.dpp_guard_seller_debt_stop() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_seller_debt_requests q
            where q.seller = new.seller and q.due_at <= clock_timestamp()
              and not exists(select from app.dpp_reversal_attempts a where a.booking_id = q.booking_id and a.outcome = 'created')
              and not exists(select from app.dpp_seller_debt_writeoffs w where w.booking_id = q.booking_id)) then
  raise exception 'dpp_seller_debt_overdue';
 end if;
 return new;
end $$;
create trigger dpp_seller_debt_stop before insert on app.dpp_price_snapshot
 for each row execute function app.dpp_guard_seller_debt_stop();

create trigger dpp_seller_debt_requests_immutable before update or delete on app.dpp_seller_debt_requests for each row execute function app.dpp_pc_immutable();
alter table app.dpp_seller_debt_requests enable row level security;
revoke all on app.dpp_seller_debt_requests from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_debt_request(), app.dpp_guard_seller_debt_stop() from public, anon, authenticated, service_role;
