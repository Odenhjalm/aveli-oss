create table app.dpp_price_snapshot (
    reservation_id uuid primary key,
    mode text not null check (mode in ('live','test')),
    live_reservation_id uuid generated always as (case when mode='live' then reservation_id end) stored references app.dpp_reservations,
    unique(reservation_id,mode),
    slot_id uuid not null,
    live_slot_id uuid generated always as (case when mode='live' then slot_id end) stored references app.dpp_practice_slots,
    seller uuid not null references app.auth_subjects(user_id),
    buyer uuid not null references app.auth_subjects(user_id),
    family_id uuid not null,
    live_family_id uuid generated always as (case when mode='live' then family_id end) stored references app.course_families,
    start_at timestamptz not null,
    end_at timestamptz not null,
    frozen_at timestamptz not null,
    expires_at timestamptz not null,
    gross_ore bigint not null check (gross_ore between 20000 and 2000000 and gross_ore % 100 = 0),
    currency text not null check (currency='SEK'),
    seller_ore bigint generated always as (gross_ore/5*4) stored,
    platform_ore bigint generated always as (gross_ore/5) stored,
    price_representation text generated always as ('total_per_offered_session'::text) stored,
    terms_ref text not null check (btrim(terms_ref)<>''),
    seller_status_ref text not null check (btrim(seller_status_ref)<>''),
    rounding_ref text not null check (rounding_ref='C5B-Q01'),
    check (buyer<>seller and end_at>start_at and start_at>frozen_at and start_at<=frozen_at+interval '1080 hours'),
    check (expires_at=frozen_at+interval '30 minutes'),
    unique(reservation_id,slot_id), unique(reservation_id,gross_ore,currency)
);

create function app.dpp_check_snapshot() returns trigger language plpgsql
set search_path=pg_catalog as $$
begin
    if new.mode='test' then return new; end if;
    if not exists (select 1 from app.dpp_reservations r
        join app.dpp_practice_slots sl on sl.id=r.slot_id
        join app.dpp_session_revisions rev on rev.id=sl.session_revision_id
        join app.dpp_practice_sessions s on s.id=rev.session_id
        where r.id=new.reservation_id and rev.mode='pro' and r.state='active'
          and (r.slot_id,r.provider_subject_id,r.recipient_subject_id,r.starts_at,r.ends_at,r.reserved_at,r.expires_at)
            =(new.slot_id,new.seller,new.buyer,new.start_at,new.end_at,new.frozen_at,new.expires_at)
          and (s.family_id,s.provider_subject_id,sl.starts_at,sl.ends_at)=(new.family_id,new.seller,new.start_at,new.end_at)
        for share of r,sl,rev,s) then raise exception 'reservation_snapshot_mismatch'; end if;
    return new;
end $$;
create trigger snapshot_source before insert on app.dpp_price_snapshot
    for each row execute function app.dpp_check_snapshot();

create table app.dpp_session_payment (
    id uuid primary key,
    reservation_id uuid not null unique references app.dpp_price_snapshot,
    checkout_ref text not null unique check(btrim(checkout_ref)<>''),
    intent_ref text not null unique check(btrim(intent_ref)<>''),
    transfer_group text not null unique check(btrim(transfer_group)<>''),
    idempotency_ref uuid not null unique,
    mode text not null check(mode in ('test','live')),
    unique(id,reservation_id,mode),
    foreign key(reservation_id,mode) references app.dpp_price_snapshot(reservation_id,mode)
);
create table app.dpp_verified_charge (
    payment_id uuid primary key,
    reservation_id uuid not null unique,
    mode text not null,
    evidence_ref uuid not null unique,
    provider_event text not null check(btrim(provider_event)<>''),
    charge_ref text not null check(btrim(charge_ref)<>''),
    gross_ore bigint not null, currency text not null,
    verified_at timestamptz not null,
    unique(mode,provider_event),unique(mode,charge_ref),
    unique(reservation_id,mode,charge_ref,evidence_ref),
    foreign key(payment_id,reservation_id,mode) references app.dpp_session_payment(id,reservation_id,mode),
    foreign key(reservation_id,gross_ore,currency) references app.dpp_price_snapshot(reservation_id,gross_ore,currency)
);
create table app.dpp_paid_booking (
    id uuid primary key,
    reservation_id uuid not null unique references app.dpp_verified_charge(reservation_id),
    slot_id uuid not null unique,
    foreign key(reservation_id,slot_id) references app.dpp_price_snapshot(reservation_id,slot_id)
);
create function app.dpp_check_conversion() returns trigger language plpgsql
set search_path=pg_catalog as $$
declare locked_state text; cutoff timestamptz; frozen timestamptz; received timestamptz; checked_at timestamptz;
begin
    if exists(select from app.dpp_verified_charge c join app.dpp_price_snapshot s using(reservation_id)
              where c.reservation_id=new.reservation_id and c.mode='test' and c.verified_at>=s.frozen_at
                and c.verified_at<=clock_timestamp() and c.verified_at<s.expires_at) then return new; end if;
    select r.state,least(s.start_at,s.expires_at),s.frozen_at,c.verified_at
      into locked_state,cutoff,frozen,received
      from app.dpp_verified_charge c
      join app.dpp_price_snapshot s using(reservation_id)
      join app.dpp_reservations r on r.id=c.reservation_id
      where r.id=new.reservation_id and c.mode='live' for update of r;
    checked_at := clock_timestamp();
    if not found or locked_state<>'active' or received<frozen or received>checked_at
       or checked_at>=cutoff then raise exception 'reservation_not_convertible'; end if;
    return new;
end $$;
create trigger booking_admission before insert on app.dpp_paid_booking
    for each row execute function app.dpp_check_conversion();

create view app.dpp_booking_ledger with (security_invoker=true) as
select c.reservation_id,b.id as booking_id,s.buyer,s.seller,s.family_id,p.transfer_group,
       c.mode,c.charge_ref,c.evidence_ref,c.verified_at,c.currency,leg.kind,leg.amount_ore
from app.dpp_verified_charge c join app.dpp_price_snapshot s using(reservation_id)
join app.dpp_session_payment p on p.id=c.payment_id
left join app.dpp_paid_booking b on b.reservation_id=c.reservation_id
cross join lateral (values ('payment_verified',s.gross_ore),
      ('platform_share_retained',s.platform_ore),('seller_share_held',s.seller_ore)) leg(kind,amount_ore);

create table app.dpp_booking_adjustment (
    evidence_ref uuid primary key,
    booking_id uuid not null references app.dpp_paid_booking,
    reservation_id uuid not null,
    mode text not null,
    charge_ref text not null,
    payment_evidence_ref uuid not null,
    source_ref text not null check(btrim(source_ref)<>''),
    event_kind text not null check(event_kind in ('credited','payout_verified','refund','entitlement_and_fee_cancelled')),
    parent_ref uuid not null,
    booked_on date not null,
    amount_ore bigint not null check(amount_ore>0),
    fee_ore bigint,
    tax_ore bigint,
    unique(mode,source_ref),
    unique(booking_id,event_kind),
    check ((event_kind in ('credited','entitlement_and_fee_cancelled') and fee_ore is not null and fee_ore>=0
        and tax_ore is not null and tax_ore>=0)
        or (event_kind in ('payout_verified','refund') and fee_ore is null and tax_ore is null)),
    foreign key(reservation_id,mode,charge_ref,payment_evidence_ref)
       references app.dpp_verified_charge(reservation_id,mode,charge_ref,evidence_ref)
);
create function app.dpp_check_booking_adjustment() returns trigger language plpgsql set search_path=pg_catalog as $$
declare basis record; credit app.dpp_booking_adjustment; refund_day date;
begin
    select s.gross_ore,s.seller_ore,s.platform_ore,c.verified_at into strict basis
    from app.dpp_paid_booking b join app.dpp_price_snapshot s using(reservation_id)
      join app.dpp_verified_charge c using(reservation_id)
    where b.id=new.booking_id and b.reservation_id=new.reservation_id for update of b;
    if new.evidence_ref=new.payment_evidence_ref or new.booked_on<(basis.verified_at at time zone 'Europe/Stockholm')::date
      or new.booked_on>(clock_timestamp() at time zone 'Europe/Stockholm')::date
      then raise exception 'booking_event_date_or_source_invalid'; end if;
    select booked_on into refund_day from app.dpp_booking_adjustment where booking_id=new.booking_id and event_kind='refund';
    if new.event_kind in ('credited','refund') then
       if new.parent_ref<>new.payment_evidence_ref
         or (new.event_kind='refund' and new.amount_ore<>basis.gross_ore)
         or (new.event_kind='credited' and (refund_day is not null or new.amount_ore+new.tax_ore<>basis.seller_ore or new.fee_ore<>basis.platform_ore))
       then raise exception 'booking_event_mismatch'; end if;
    else
       select * into strict credit from app.dpp_booking_adjustment where booking_id=new.booking_id and event_kind='credited';
       if new.parent_ref<>credit.evidence_ref or new.booked_on<credit.booked_on or new.amount_ore<>credit.amount_ore
         or (new.event_kind='payout_verified' and refund_day is not null)
         or (new.event_kind='entitlement_and_fee_cancelled' and (refund_day is null or new.booked_on<refund_day
              or new.fee_ore<>credit.fee_ore or new.tax_ore<>credit.tax_ore))
       then raise exception 'booking_adjustment_parent_mismatch'; end if;
    end if;
    return new;
end $$;
create trigger dpp_adjustment_admission before insert on app.dpp_booking_adjustment
for each row execute function app.dpp_check_booking_adjustment();
create table app.dpp_accounting_test_access (
    actor uuid primary key references app.auth_subjects(user_id),
    valid_until timestamptz not null
);
create function app.dpp_reject_mutation() returns trigger language plpgsql as $$
begin raise exception 'immutable_session_money_fact'; end $$;
do $$ declare t text; begin
 foreach t in array array['dpp_price_snapshot','dpp_session_payment','dpp_verified_charge','dpp_paid_booking','dpp_booking_adjustment'] loop
    execute format('create trigger immutable before update or delete or truncate on app.%I
        for each statement execute function app.dpp_reject_mutation()',t);
 end loop;
end $$;
create view app.dpp_booking_accounting_events with (security_invoker=true) as
with payments as (
  select booking_id,seller,buyer,mode,charge_ref,currency,evidence_ref,verified_at,amount_ore
  from app.dpp_booking_ledger
  where kind='payment_verified' and booking_id is not null
)
select booking_id,seller,buyer,mode,(verified_at at time zone 'Europe/Stockholm')::date as booked_on,
       'payment'::text as event_kind,amount_ore,null::bigint as fee_ore,null::bigint as tax_ore,
       currency,evidence_ref
from payments
union all
select p.booking_id,p.seller,p.buyer,a.mode,a.booked_on,a.event_kind,a.amount_ore,a.fee_ore,a.tax_ore,
       p.currency,a.evidence_ref
from app.dpp_booking_adjustment a left join payments p
  on (a.booking_id,a.mode,a.charge_ref,a.payment_evidence_ref) =
     (p.booking_id,p.mode,p.charge_ref,p.evidence_ref);
do $$ declare obj text; begin
  foreach obj in array array['dpp_price_snapshot','dpp_session_payment','dpp_verified_charge','dpp_paid_booking',
      'dpp_booking_adjustment','dpp_accounting_test_access','dpp_booking_ledger','dpp_booking_accounting_events'] loop
    execute format('revoke all on app.%I from public,anon,authenticated,service_role',obj);
    if obj not in ('dpp_booking_ledger','dpp_booking_accounting_events') then
      execute format('alter table app.%I enable row level security',obj);
    end if;
  end loop;
end $$;
revoke all on function app.dpp_check_snapshot(),app.dpp_check_conversion(),app.dpp_check_booking_adjustment(),app.dpp_reject_mutation()
from public,anon,authenticated,service_role;
