create table app.dpp_booking_money_events (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_paid_booking(id),
 kind text not null check (kind in (
   'buyer_confirmed','buyer_cancelled','seller_cancelled','seller_not_held','buyer_withdrew',
   'objection_opened','objection_withdrawn','objection_upheld','objection_rejected',
   'objection_escalated','objection_auto_refund','objection_superseded')),
 actor uuid references app.auth_subjects(user_id),
 reason text check (reason in ('not_held','cut_short','other')),
 recorded_at timestamptz not null default clock_timestamp(),
 command_id uuid unique,
 unique (booking_id, kind),
 check ((kind = 'objection_opened') = (reason is not null)),
 check ((kind in ('objection_escalated','objection_auto_refund','objection_superseded')) = (actor is null)),
 check ((actor is null) = (command_id is null))
);
create index dpp_booking_money_events_booking_idx on app.dpp_booking_money_events(booking_id, recorded_at);

create table app.dpp_objection_notes (
 booking_id uuid primary key references app.dpp_paid_booking(id),
 body text not null check (char_length(btrim(body)) between 1 and 500),
 recorded_at timestamptz not null default clock_timestamp()
);

create table app.dpp_refund_requests (
 booking_id uuid primary key references app.dpp_paid_booking(id),
 basis text not null check (basis in (
   'buyer_cancelled','seller_cancelled','seller_not_held','buyer_withdrew','objection_upheld','objection_auto_refund')),
 basis_event_id uuid not null unique references app.dpp_booking_money_events(id),
 amount_ore bigint not null check (amount_ore > 0),
 idempotency_key text not null unique check (idempotency_key = 'dpp-refund-' || booking_id::text),
 requested_at timestamptz not null default clock_timestamp()
);

create table app.dpp_refund_attempts (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_refund_requests(booking_id),
 attempt_no integer not null check (attempt_no > 0),
 attempted_at timestamptz not null default clock_timestamp(),
 outcome text not null check (outcome in ('created','failed','unknown')),
 provider_ref text check (provider_ref is null or provider_ref ~ '^re_[A-Za-z0-9]+$'),
 unique (booking_id, attempt_no),
 check ((outcome = 'created') = (provider_ref is not null))
);

create function app.dpp_guard_booking_money_event() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare
 basis record;
 case_open boolean;
 case_seen boolean;
begin
 select s.buyer, s.seller into strict basis
   from app.dpp_paid_booking b join app.dpp_price_snapshot s using (reservation_id)
  where b.id = new.booking_id for update of b;
 if exists(select from app.dpp_refund_requests where booking_id = new.booking_id) then
  raise exception 'dpp_booking_money_refund_already_owed';
 end if;
 if new.kind in ('buyer_confirmed','buyer_cancelled','buyer_withdrew','objection_opened','objection_withdrawn')
    and new.actor is distinct from basis.buyer then
  raise exception 'dpp_booking_money_not_the_buyer';
 end if;
 if new.kind in ('seller_cancelled','seller_not_held') and new.actor is distinct from basis.seller then
  raise exception 'dpp_booking_money_not_the_seller';
 end if;
 if new.kind in ('objection_upheld','objection_rejected') and new.actor in (basis.buyer, basis.seller) then
  raise exception 'dpp_booking_money_party_cannot_decide';
 end if;
 select exists(select from app.dpp_booking_money_events where booking_id = new.booking_id and kind = 'objection_opened')
   into case_seen;
 select case_seen and not exists(select from app.dpp_booking_money_events where booking_id = new.booking_id
   and kind in ('objection_withdrawn','objection_upheld','objection_rejected','objection_auto_refund','objection_superseded'))
   into case_open;
 if new.kind = 'objection_opened' and case_seen then
  raise exception 'dpp_booking_money_one_case_per_booking';
 end if;
 if new.kind = 'objection_opened' and exists(select from app.dpp_booking_money_events
    where booking_id = new.booking_id and kind = 'buyer_confirmed') then
  raise exception 'dpp_booking_money_confirmation_is_final';
 end if;
 if new.kind in ('objection_withdrawn','objection_upheld','objection_rejected','objection_escalated',
                 'objection_auto_refund','objection_superseded') and not case_open then
  raise exception 'dpp_booking_money_no_open_case';
 end if;
 if new.kind = 'buyer_confirmed' and case_open then
  raise exception 'dpp_booking_money_case_open';
 end if;
 return new;
end $$;
create trigger dpp_booking_money_event_guard before insert on app.dpp_booking_money_events
 for each row execute function app.dpp_guard_booking_money_event();

create function app.dpp_guard_refund_request() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if not exists(select from app.dpp_booking_money_events e
     join app.dpp_paid_booking b on b.id = e.booking_id
     join app.dpp_price_snapshot s on s.reservation_id = b.reservation_id
    where e.id = new.basis_event_id and e.booking_id = new.booking_id and e.kind = new.basis
      and s.gross_ore = new.amount_ore) then
  raise exception 'dpp_refund_request_basis_mismatch';
 end if;
 return new;
end $$;
create trigger dpp_refund_request_guard before insert on app.dpp_refund_requests
 for each row execute function app.dpp_guard_refund_request();

create function app.dpp_reject_note_update() returns trigger language plpgsql as $$
begin raise exception 'dpp_objection_note_immutable'; end $$;
create trigger dpp_objection_notes_no_update before update on app.dpp_objection_notes
 for each row execute function app.dpp_reject_note_update();

create trigger dpp_booking_money_events_immutable before update or delete on app.dpp_booking_money_events for each row execute function app.dpp_pc_immutable();
create trigger dpp_refund_requests_immutable before update or delete on app.dpp_refund_requests for each row execute function app.dpp_pc_immutable();
create trigger dpp_refund_attempts_immutable before update or delete on app.dpp_refund_attempts for each row execute function app.dpp_pc_immutable();
alter table app.dpp_booking_money_events enable row level security;
alter table app.dpp_objection_notes enable row level security;
alter table app.dpp_refund_requests enable row level security;
alter table app.dpp_refund_attempts enable row level security;
revoke all on app.dpp_booking_money_events, app.dpp_objection_notes, app.dpp_refund_requests, app.dpp_refund_attempts
 from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_booking_money_event(), app.dpp_guard_refund_request(), app.dpp_reject_note_update()
 from public, anon, authenticated, service_role;
