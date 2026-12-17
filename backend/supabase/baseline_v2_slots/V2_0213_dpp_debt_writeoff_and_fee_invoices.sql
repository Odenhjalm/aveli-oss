-- An invoice refers to the status snapshot frozen for the booking.

create table app.dpp_seller_debt_writeoffs (
 booking_id uuid primary key references app.dpp_transfer_reversals(booking_id),
 amount_ore bigint not null check (amount_ore > 0),
 actor uuid not null references app.auth_subjects(user_id),
 command_id uuid not null unique,
 note text check (note is null or char_length(btrim(note)) between 1 and 500),
 decided_at timestamptz not null default clock_timestamp()
);

create function app.dpp_guard_debt_writeoff() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 v record;
 parties record;
begin
 select * into strict v from app.dpp_transfer_reversals where booking_id = new.booking_id for update;
 if exists(select from app.dpp_reversal_attempts where booking_id = new.booking_id and outcome = 'created')
    or coalesce((select outcome from app.dpp_reversal_attempts where booking_id = new.booking_id
                  order by attempt_no desc limit 1), '') <> 'insufficient_funds' then
  raise exception 'dpp_debt_writeoff_no_open_debt';
 end if;
 if new.amount_ore <> v.amount_ore then
  raise exception 'dpp_debt_writeoff_amount_mismatch';
 end if;
 select s.buyer, s.seller into strict parties from app.dpp_paid_booking b join app.dpp_price_snapshot s using (reservation_id)
  where b.id = new.booking_id;
 if new.actor in (parties.buyer, parties.seller) then
  raise exception 'dpp_debt_writeoff_party_cannot_decide';
 end if;
 return new;
end $$;
create trigger dpp_debt_writeoff_guard before insert on app.dpp_seller_debt_writeoffs
 for each row execute function app.dpp_guard_debt_writeoff();

create function app.dpp_guard_reversal_after_writeoff() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_seller_debt_writeoffs where booking_id = new.booking_id) then
  raise exception 'dpp_reversal_debt_written_off';
 end if;
 return new;
end $$;
create trigger dpp_reversal_after_writeoff before insert on app.dpp_reversal_attempts
 for each row execute function app.dpp_guard_reversal_after_writeoff();

create table app.dpp_fee_vat_basis (
 id uuid primary key default gen_random_uuid(),
 valid_from date not null unique,
 rate_bp integer not null check (rate_bp between 0 and 2500),
 issuer_name text not null check (char_length(btrim(issuer_name)) between 1 and 200),
 issuer_org_no text not null check (issuer_org_no ~ '^[0-9]{6}-[0-9]{4}$'),
 issuer_address text not null check (char_length(btrim(issuer_address)) between 1 and 300),
 vat_number text not null check (vat_number ~ '^SE[0-9]{12}$'),
 decided_by uuid not null references app.auth_subjects(user_id),
 decision_ref text not null check (char_length(btrim(decision_ref)) between 1 and 300),
 recorded_at timestamptz not null default clock_timestamp()
);

create table app.dpp_fee_invoices (
 id uuid primary key default gen_random_uuid(),
 number integer not null unique check (number > 0),
 kind text not null check (kind in ('invoice','credit_note')),
 booking_id uuid not null references app.dpp_paid_booking(id),
 credits uuid unique references app.dpp_fee_invoices(id),
 seller uuid not null references app.auth_subjects(user_id),
 vat_basis_id uuid not null references app.dpp_fee_vat_basis(id),
 issued_on date not null,
 fee_ore bigint not null check (fee_ore > 0),
 rate_bp integer not null,
 vat_ore bigint not null check (vat_ore >= 0),
 net_ore bigint not null check (net_ore >= 0),
 seller_identity jsonb check (seller_identity is null or jsonb_typeof(seller_identity) = 'object'),
 issued_at timestamptz not null default clock_timestamp(),
 unique (booking_id, kind),
 check ((kind = 'credit_note') = (credits is not null)),
 check (net_ore + vat_ore = fee_ore)
);
create index dpp_fee_invoices_seller_idx on app.dpp_fee_invoices(seller, issued_on);

create function app.dpp_guard_fee_invoice() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 s record;
 basis record;
 original record;
begin
 lock table app.dpp_fee_invoices in share row exclusive mode;
 if new.number <> coalesce((select max(number) from app.dpp_fee_invoices), 0) + 1 then
  raise exception 'dpp_fee_invoice_number_not_next';
 end if;
 select p.seller, p.platform_ore, a.trader_identity into strict s
   from app.dpp_paid_booking b join app.dpp_price_snapshot p using (reservation_id)
   left join app.dpp_seller_terms_acceptances a on a.id::text = p.terms_ref and a.seller = p.seller
  where b.id = new.booking_id;
 if new.kind = 'invoice' then
  if not exists(select from app.dpp_transfer_attempts where booking_id = new.booking_id and outcome = 'created') then
   raise exception 'dpp_fee_invoice_fee_not_earned';
  end if;
  select * into basis from app.dpp_fee_vat_basis where valid_from <= new.issued_on order by valid_from desc limit 1;
  if basis.id is null or basis.id <> new.vat_basis_id then
   raise exception 'dpp_fee_invoice_basis_mismatch';
  end if;
  if new.seller <> s.seller or new.fee_ore <> s.platform_ore or new.rate_bp <> basis.rate_bp
     or new.vat_ore <> round(new.fee_ore * basis.rate_bp / (10000.0 + basis.rate_bp))
     or new.seller_identity is distinct from s.trader_identity then
   raise exception 'dpp_fee_invoice_amount_mismatch';
  end if;
 else
  select * into original from app.dpp_fee_invoices where id = new.credits and kind = 'invoice' and booking_id = new.booking_id;
  if original.id is null then
   raise exception 'dpp_fee_invoice_credit_mismatch';
  end if;
  if not exists(select from app.dpp_booking_adjustment where booking_id = new.booking_id and event_kind = 'refund') then
   raise exception 'dpp_fee_invoice_refund_not_booked';
  end if;
  if (new.seller, new.vat_basis_id, new.fee_ore, new.rate_bp, new.vat_ore, new.net_ore)
     is distinct from (original.seller, original.vat_basis_id, original.fee_ore, original.rate_bp, original.vat_ore, original.net_ore)
     or new.seller_identity is distinct from original.seller_identity or new.issued_on < original.issued_on then
   raise exception 'dpp_fee_invoice_credit_mismatch';
  end if;
 end if;
 return new;
end $$;
create trigger dpp_fee_invoice_guard before insert on app.dpp_fee_invoices
 for each row execute function app.dpp_guard_fee_invoice();

create trigger dpp_seller_debt_writeoffs_immutable before update or delete on app.dpp_seller_debt_writeoffs for each row execute function app.dpp_pc_immutable();
create trigger dpp_fee_vat_basis_immutable before update or delete on app.dpp_fee_vat_basis for each row execute function app.dpp_pc_immutable();
create trigger dpp_fee_invoices_immutable before update or delete on app.dpp_fee_invoices for each row execute function app.dpp_pc_immutable();
alter table app.dpp_seller_debt_writeoffs enable row level security;
alter table app.dpp_fee_vat_basis enable row level security;
alter table app.dpp_fee_invoices enable row level security;
revoke all on app.dpp_seller_debt_writeoffs, app.dpp_fee_vat_basis, app.dpp_fee_invoices
 from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_debt_writeoff(), app.dpp_guard_reversal_after_writeoff(), app.dpp_guard_fee_invoice()
 from public, anon, authenticated, service_role;
