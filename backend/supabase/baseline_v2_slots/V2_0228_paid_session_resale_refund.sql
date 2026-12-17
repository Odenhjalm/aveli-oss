alter table app.dpp_paid_booking drop constraint dpp_paid_booking_slot_id_key;
create index dpp_paid_booking_slot_idx on app.dpp_paid_booking(slot_id);

create table app.dpp_unbooked_refund_requests (
 reservation_id uuid primary key references app.dpp_reservations(id),
 mode text not null check(mode in ('test','live')),
 charge_ref text not null,
 payment_evidence_ref uuid not null,
 amount_ore bigint not null check(amount_ore>0),
 currency text not null check(currency='SEK'),
 reason text not null check(reason in ('released','expired','started','fulfillment_failed')),
 idempotency_key text not null unique
   check(idempotency_key='dpp-unbooked-refund-'||reservation_id::text),
 requested_at timestamptz not null default clock_timestamp(),
 foreign key(reservation_id,mode,charge_ref,payment_evidence_ref)
   references app.dpp_verified_charge(reservation_id,mode,charge_ref,evidence_ref),
 foreign key(reservation_id,amount_ore,currency)
   references app.dpp_price_snapshot(reservation_id,gross_ore,currency),
 unique(reservation_id,mode,charge_ref,payment_evidence_ref,amount_ore,currency)
);

create table app.dpp_unbooked_refund_attempts (
 id uuid primary key default gen_random_uuid(),
 reservation_id uuid not null references app.dpp_unbooked_refund_requests,
 attempt_no integer not null check(attempt_no>0),
 phase text not null check(phase in ('intent','result')),
 outcome text not null check(outcome in ('sent','created','unknown','failed')),
 provider_ref text check(provider_ref is null or provider_ref ~ '^re_[A-Za-z0-9]+$'),
 attempted_at timestamptz not null default clock_timestamp(),
 unique(reservation_id,attempt_no,phase),
 check((phase='intent' and attempt_no=1 and outcome='sent' and provider_ref is null)
    or (phase='result' and outcome in ('created','unknown','failed')
        and ((outcome='created')=(provider_ref is not null))))
);
create unique index dpp_unbooked_refund_one_intent
 on app.dpp_unbooked_refund_attempts(reservation_id) where phase='intent';

create table app.dpp_unbooked_refund_receipts (
 reservation_id uuid primary key references app.dpp_unbooked_refund_requests,
 evidence_ref uuid not null unique,
 source_ref text not null check(source_ref ~ '^re_[A-Za-z0-9]+$'),
 event_ref text not null check(btrim(event_ref)<>''),
 charge_ref text not null,
 payment_evidence_ref uuid not null,
 mode text not null,
 amount_ore bigint not null check(amount_ore>0),
 currency text not null,
 booked_on date not null,
 verified_at timestamptz not null default clock_timestamp(),
 unique(mode,source_ref),
 unique(mode,event_ref),
 foreign key(reservation_id,mode,charge_ref,payment_evidence_ref,amount_ore,currency)
   references app.dpp_unbooked_refund_requests
     (reservation_id,mode,charge_ref,payment_evidence_ref,amount_ore,currency)
);

create function app.dpp_lock_paid_reservation(p_reservation_id uuid) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare basis app.dpp_price_snapshot;
begin
 select * into basis from app.dpp_price_snapshot where reservation_id=p_reservation_id;
 if not found then raise exception 'dpp_paid_reservation_missing'; end if;
 perform app.dpp_lock_subjects(array[basis.seller,basis.buyer]);
 perform id from app.dpp_practice_slots where id=basis.slot_id for update;
 perform id from app.dpp_reservations where id=p_reservation_id for update;
 perform reservation_id from app.dpp_price_snapshot where reservation_id=p_reservation_id for update;
end $$;

create function app.dpp_paid_reservation_convertible(p_reservation_id uuid) returns boolean
language plpgsql set search_path=pg_catalog,app as $$
declare basis record; checked_at timestamptz;
begin
 perform app.dpp_lock_paid_reservation(p_reservation_id);
 select s.*,r.state as reservation_state,r.slot_id as reserved_slot,
        r.provider_subject_id,r.recipient_subject_id,r.starts_at,r.ends_at,
        r.reserved_at,r.expires_at as reserved_until,c.verified_at,c.mode as charge_mode,
        sl.starts_at as slot_start,sl.ends_at as slot_end,sl.withdrawn_at,
        v.mode as session_mode,v.price_ore as revision_price,
        sess.provider_subject_id as session_seller,sess.family_id as session_family,
        sess.origin as session_origin
 into basis
 from app.dpp_price_snapshot s
 join app.dpp_verified_charge c using(reservation_id)
 join app.dpp_reservations r on r.id=s.reservation_id
 join app.dpp_practice_slots sl on sl.id=s.slot_id
 join app.dpp_session_revisions v on v.id=sl.session_revision_id
 join app.dpp_practice_sessions sess on sess.id=v.session_id
 where s.reservation_id=p_reservation_id;
 if not found then return false; end if;
 checked_at:=clock_timestamp();
 if basis.reservation_state<>'active'
    or (basis.slot_id,basis.seller,basis.buyer,basis.start_at,basis.end_at,
        basis.frozen_at,basis.expires_at)
       is distinct from
       (basis.reserved_slot,basis.provider_subject_id,basis.recipient_subject_id,
        basis.starts_at,basis.ends_at,basis.reserved_at,basis.reserved_until)
    or (basis.seller,basis.family_id,basis.start_at,basis.end_at)
       is distinct from
       (basis.session_seller,basis.session_family,basis.slot_start,basis.slot_end)
    or basis.session_mode<>'pro'
    or basis.withdrawn_at is not null
    or (basis.session_origin in ('teacher','pro') and basis.revision_price is distinct from basis.gross_ore)
    or basis.charge_mode<>basis.mode
    or basis.verified_at<basis.frozen_at or basis.verified_at>checked_at
    or checked_at>=least(basis.start_at,basis.expires_at)
    or not app.dpp_subject_active(basis.seller) or not app.dpp_subject_active(basis.buyer)
    or exists(select from app.company_session_purchases where reservation_id=p_reservation_id)
    or exists(select from app.dpp_unbooked_refund_requests where reservation_id=p_reservation_id)
 then return false; end if;
 if (select count(*) from app.dpp_participant_time_claims
      where reservation_id=p_reservation_id and active
        and subject_id in (basis.seller,basis.buyer)
        and (starts_at,ends_at)=(basis.start_at,basis.end_at))<>2
 then return false; end if;
 if exists(select from app.dpp_participant_time_claims tc
    where tc.active and tc.subject_id in (basis.seller,basis.buyer)
      and tc.reservation_id is distinct from p_reservation_id
      and tstzrange(tc.starts_at,tc.ends_at,'[)') && tstzrange(basis.start_at,basis.end_at,'[)'))
 then return false; end if;
 if exists(select from app.dpp_paid_booking b join app.dpp_price_snapshot s using(reservation_id)
    where b.reservation_id<>p_reservation_id
      and (s.seller in (basis.seller,basis.buyer) or s.buyer in (basis.seller,basis.buyer))
      and tstzrange(s.start_at,s.end_at,'[)') && tstzrange(basis.start_at,basis.end_at,'[)')
      and not exists(select from app.dpp_booking_adjustment a where a.booking_id=b.id and a.event_kind='refund')
      and not exists(select from app.dpp_refund_requests q where q.booking_id=b.id)
      and not exists(select from app.dpp_session_disputes d
         join app.dpp_dispute_outcomes o using(dispute_ref)
         where d.booking_id=b.id and o.outcome='lost' and o.credited_ore>=s.gross_ore))
 then return false; end if;
 return true;
end $$;

create or replace function app.dpp_check_conversion() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
 perform app.dpp_lock_paid_reservation(new.reservation_id);
 if exists(select from app.dpp_verified_charge c join app.dpp_price_snapshot s using(reservation_id)
    where c.reservation_id=new.reservation_id and c.mode='test' and s.mode='test'
      and s.slot_id=new.slot_id
      and c.verified_at>=s.frozen_at and c.verified_at<=clock_timestamp()
      and c.verified_at<s.expires_at
      and not exists(select from app.dpp_reservations r where r.id=s.reservation_id)
      and not exists(select from app.dpp_practice_slots sl where sl.id=s.slot_id))
 then return new; end if;
 if not app.dpp_paid_reservation_convertible(new.reservation_id)
    or not exists(select from app.dpp_price_snapshot where reservation_id=new.reservation_id and slot_id=new.slot_id)
 then raise exception 'reservation_not_convertible'; end if;
 return new;
end $$;

create function app.dpp_guard_unbooked_refund_request() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare basis record; checked_at timestamptz;
begin
 perform app.dpp_lock_paid_reservation(new.reservation_id);
 if exists(select from app.dpp_paid_booking where reservation_id=new.reservation_id) then
  raise exception 'dpp_unbooked_refund_booking_exists';
 end if;
 select r.state,s.start_at,s.expires_at into basis
 from app.dpp_reservations r join app.dpp_price_snapshot s on s.reservation_id=r.id
 where r.id=new.reservation_id
   and (r.slot_id,r.provider_subject_id,r.recipient_subject_id,r.starts_at,r.ends_at,r.reserved_at,r.expires_at)
     =(s.slot_id,s.seller,s.buyer,s.start_at,s.end_at,s.frozen_at,s.expires_at);
 if not found then raise exception 'dpp_unbooked_refund_basis_mismatch'; end if;
 checked_at:=clock_timestamp();
 if app.dpp_paid_reservation_convertible(new.reservation_id) then
  raise exception 'dpp_unbooked_refund_still_convertible';
 end if;
 if (new.reason='released' and basis.state<>'released')
    or (new.reason='expired' and basis.state<>'expired' and checked_at<basis.expires_at)
    or (new.reason='started' and checked_at<basis.start_at)
 then raise exception 'dpp_unbooked_refund_reason_mismatch'; end if;
 return new;
end $$;
create trigger dpp_unbooked_refund_request_guard before insert on app.dpp_unbooked_refund_requests
 for each row execute function app.dpp_guard_unbooked_refund_request();

create function app.dpp_guard_unbooked_refund_attempt() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
 perform app.dpp_lock_paid_reservation(new.reservation_id);
 if new.phase='intent' and exists(select from app.dpp_unbooked_refund_receipts where reservation_id=new.reservation_id) then
  raise exception 'dpp_unbooked_refund_already_verified';
 end if;
 if new.phase='result' and not exists(select from app.dpp_unbooked_refund_attempts
       where reservation_id=new.reservation_id and phase='intent' and attempt_no=1) then
  raise exception 'dpp_unbooked_refund_intent_missing';
 end if;
 if new.outcome='created' and exists(select from app.dpp_unbooked_refund_attempts
       where reservation_id=new.reservation_id and outcome='created' and provider_ref<>new.provider_ref) then
  raise exception 'dpp_unbooked_refund_source_changed';
 end if;
 return new;
end $$;
create trigger dpp_unbooked_refund_attempt_guard before insert on app.dpp_unbooked_refund_attempts
 for each row execute function app.dpp_guard_unbooked_refund_attempt();

create function app.dpp_guard_unbooked_refund_receipt() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare charged_at timestamptz;
begin
 perform app.dpp_lock_paid_reservation(new.reservation_id);
 if exists(select from app.dpp_paid_booking where reservation_id=new.reservation_id) then
  raise exception 'dpp_unbooked_refund_booking_exists';
 end if;
 select verified_at into strict charged_at from app.dpp_verified_charge where reservation_id=new.reservation_id;
 if new.evidence_ref=new.payment_evidence_ref
    or new.booked_on<(charged_at at time zone 'Europe/Stockholm')::date
    or new.booked_on>(clock_timestamp() at time zone 'Europe/Stockholm')::date
    or new.verified_at<charged_at or new.verified_at>clock_timestamp() then
  raise exception 'dpp_unbooked_refund_date_or_source_invalid';
 end if;
 if exists(select from app.dpp_unbooked_refund_attempts where reservation_id=new.reservation_id
      and outcome='created' and provider_ref<>new.source_ref) then
  raise exception 'dpp_unbooked_refund_source_changed';
 end if;
 return new;
end $$;
create trigger dpp_unbooked_refund_receipt_guard before insert on app.dpp_unbooked_refund_receipts
 for each row execute function app.dpp_guard_unbooked_refund_receipt();

do $private_carriers$
declare relation text;
begin
 foreach relation in array array['dpp_unbooked_refund_requests','dpp_unbooked_refund_attempts','dpp_unbooked_refund_receipts'] loop
  execute format('create trigger immutable before update or delete or truncate on app.%I for each statement execute function app.dpp_reject_mutation()',relation);
  execute format('alter table app.%I enable row level security',relation);
  execute format('revoke all on app.%I from public,anon,authenticated,service_role',relation);
 end loop;
end $private_carriers$;

create or replace view app.dpp_booking_accounting_events with (security_invoker=true) as
with payments as (
 select reservation_id,booking_id,seller,buyer,mode,charge_ref,currency,evidence_ref,verified_at,amount_ore
 from app.dpp_booking_ledger where kind='payment_verified'
)
select booking_id,seller,buyer,mode,(verified_at at time zone 'Europe/Stockholm')::date as booked_on,
       'payment'::text as event_kind,amount_ore,null::bigint as fee_ore,null::bigint as tax_ore,
       currency,evidence_ref
from payments
union all
select p.booking_id,p.seller,p.buyer,a.mode,a.booked_on,a.event_kind,a.amount_ore,a.fee_ore,a.tax_ore,
       p.currency,a.evidence_ref
from app.dpp_booking_adjustment a left join payments p
 on (a.booking_id,a.mode,a.charge_ref,a.payment_evidence_ref)=
    (p.booking_id,p.mode,p.charge_ref,p.evidence_ref)
union all
select null::uuid,p.seller,p.buyer,r.mode,r.booked_on,'refund'::text,r.amount_ore,
       null::bigint,null::bigint,r.currency,r.evidence_ref
from app.dpp_unbooked_refund_receipts r join payments p
 on (r.reservation_id,r.mode,r.charge_ref,r.payment_evidence_ref)=
    (p.reservation_id,p.mode,p.charge_ref,p.evidence_ref)
where p.booking_id is null;
revoke all on app.dpp_booking_accounting_events from public,anon,authenticated,service_role;
revoke all on function app.dpp_lock_paid_reservation(uuid),app.dpp_paid_reservation_convertible(uuid),
 app.dpp_check_conversion(),app.dpp_guard_unbooked_refund_request(),
 app.dpp_guard_unbooked_refund_attempt(),app.dpp_guard_unbooked_refund_receipt()
 from public,anon,authenticated,service_role;
