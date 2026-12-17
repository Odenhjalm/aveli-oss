create table app.company_session_performers (
    id uuid primary key default gen_random_uuid(),
    performer_user_id uuid not null references app.auth_subjects(user_id),
    decision_ref text not null check (btrim(decision_ref) <> ''),
    granted_at timestamptz not null default clock_timestamp(),
    revoked_at timestamptz check (revoked_at >= granted_at)
);
create unique index company_session_one_performer on app.company_session_performers ((true)) where revoked_at is null;

create function app.company_session_performer_allowed(actor uuid) returns boolean
language sql stable set search_path=pg_catalog,app as $$
 select exists(select from app.company_session_performers g join app.auth_subjects a on a.user_id=g.performer_user_id
                where g.performer_user_id=actor and g.revoked_at is null and a.role='teacher' and a.deletion_state='active')
$$;
create function app.company_session_guard_grant() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 perform app.dpp_lock_subjects(array[new.performer_user_id]);
 if tg_op='UPDATE' and (old.revoked_at is not null or new.revoked_at is null or
      (to_jsonb(old)-'revoked_at')<>(to_jsonb(new)-'revoked_at')) then raise exception 'company_grant_immutable'; end if;
 if tg_op='INSERT' and (new.revoked_at is not null or not exists(select from app.auth_subjects
     where user_id=new.performer_user_id and role='teacher' and deletion_state='active')) then
    raise exception 'company_performer_ineligible'; end if;
 return new;
end $$;
create trigger company_performer_guard before insert or update on app.company_session_performers
 for each row execute function app.company_session_guard_grant();
create trigger company_performer_retain before delete on app.company_session_performers for each row execute function app.dpp_immutable();

alter table app.dpp_practice_sessions add column company_request_id uuid;
alter table app.dpp_practice_sessions add constraint company_session_request_required check ((origin='aveli_ab')=(company_request_id is not null));
create unique index company_session_request_key on app.dpp_practice_sessions(provider_subject_id,company_request_id) where origin='aveli_ab';
alter table app.dpp_session_revisions add column company_description text, add column delivery_method text;
alter table app.dpp_session_revisions add constraint company_session_revision_details check (
  (mode='aveli_ab' and company_description is not null and length(btrim(company_description)) between 1 and 2000
    and delivery_method is not null and length(btrim(delivery_method)) between 1 and 300)
  or (mode<>'aveli_ab' and company_description is null and delivery_method is null)
);

alter type app.order_type add value 'own_session';
alter table app.orders add column session_reservation_id uuid unique references app.dpp_reservations(id);
alter table app.orders add constraint company_order_reservation_required check (
 (order_type::text='own_session')=(session_reservation_id is not null)
);
do $extensions$
declare item record; predecessor text;
begin
 for item in select * from (values
   ('dpp_practice_sessions','dpp_practice_sessions_origin_check',$p$origin='aveli_ab'$p$),
   ('dpp_practice_sessions','dpp_practice_sessions_origin_chain',$p$origin='aveli_ab' and family_id is null and round_id is null and pin_id is null$p$),
   ('dpp_session_revisions','dpp_session_revisions_mode_check',$p$mode='aveli_ab'$p$),
   ('dpp_session_revisions','dpp_session_revisions_check',$p$mode='aveli_ab' and price_ore is not null and practice_price_minor is null and method_version_id is null and commerce_authority_ref='AVELI-OWN-SESSION-SALES-2026-12-01-v1' and commerce_authority_ref is not null$p$),
   ('orders','orders_target_by_type_check',$p$order_type::text='own_session' and course_id is null and bundle_id is null and special_offer_id is null and product_key is not null and provider='stripe' and provider is not null and currency='sek'$p$),
   ('commerce_products','commerce_products_product_type_check',$p$product_type='own_session'$p$),
   ('commerce_products','commerce_products_target_kind_check',$p$target_kind='session_revision'$p$),
   ('commerce_products','commerce_products_type_target_kind_check',$p$product_type='own_session' and target_kind='session_revision' and target_id is not null and product_key='own_session:'||target_id::text and membership_interval is null$p$)
 ) spec(rel,con,addition) loop
   select pg_get_expr(conbin,conrelid) into strict predecessor from pg_constraint
   where conrelid=format('app.%I',item.rel)::regclass and conname=item.con and contype='c';
   execute format('alter table app.%I drop constraint %I, add constraint %I check ((%s) or (%s))',
                  item.rel,item.con,item.con,predecessor,item.addition);
 end loop;
end $extensions$;

do $chain$
declare src text := pg_get_functiondef('app.dpp_validate_core_chain()'::regprocedure);
 marker text := $p$  if s.origin in ('teacher','pro') then$p$;
begin
 if length(src)-length(replace(src,marker,''))<>length(marker) then raise exception 'unexpected session chain'; end if;
 execute replace(src,marker,$p$  if s.origin='aveli_ab' or new.mode='aveli_ab' then
   if s.origin<>'aveli_ab' or new.mode<>'aveli_ab' then raise exception 'company_revision_model'; end if;
   perform app.dpp_lock_subjects(array[s.provider_subject_id]);
   if not app.company_session_performer_allowed(s.provider_subject_id) then raise exception 'company_performer_ineligible'; end if;
   return new;
  end if;
$p$||marker);
end $chain$;

create table app.company_session_publications (
    revision_id uuid primary key references app.dpp_session_revisions(id),
    published_at timestamptz not null default clock_timestamp()
);
create function app.company_session_guard_publication() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare performer uuid;
begin
 select s.provider_subject_id into strict performer from app.dpp_session_revisions v
 join app.dpp_practice_sessions s on s.id=v.session_id where v.id=new.revision_id and s.origin='aveli_ab';
 perform app.dpp_lock_subjects(array[performer]);
 if not app.company_session_performer_allowed(performer) then raise exception 'company_performer_ineligible'; end if;
 return new;
end $$;
create trigger company_session_publish before insert on app.company_session_publications for each row execute function app.company_session_guard_publication();
create trigger company_session_publication_retain before update or delete on app.company_session_publications for each row execute function app.dpp_immutable();

create table app.company_session_purchases (
    order_id uuid primary key references app.orders(id),
    reservation_id uuid unique not null references app.dpp_reservations(id),
    terms_version text not null check (btrim(terms_version)<>''),
    terms_digest text not null check (terms_digest ~ '^[0-9a-f]{64}$'),
    frozen_facts jsonb not null check (jsonb_typeof(frozen_facts)='object'),
    accepted_at timestamptz not null default clock_timestamp(),
    checkout_parameters jsonb,
    checkout_started_at timestamptz,
    confirmed_payment_id uuid unique references app.payments(id),
    confirmed_at timestamptz,
    cancelled_at timestamptz,
    fulfilled_at timestamptz,
    review_reason text,
    check ((checkout_parameters is null)=(checkout_started_at is null)),
    check ((confirmed_at is null)=(confirmed_payment_id is null)),
    check (cancelled_at is null or cancelled_at>=confirmed_at),
    check (fulfilled_at is null or (confirmed_at is not null and cancelled_at is null and fulfilled_at>=confirmed_at))
);

create function app.company_session_guard_purchase() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare reservation app.dpp_reservations%rowtype; purchase app.orders%rowtype; revision app.dpp_session_revisions%rowtype;
begin
 select * into strict reservation from app.dpp_reservations where id=new.reservation_id for update;
 select * into strict purchase from app.orders where id=new.order_id for update;
 select v.* into strict revision from app.dpp_session_revisions v join app.dpp_practice_slots sl on sl.session_revision_id=v.id
   where sl.id=reservation.slot_id and v.mode='aveli_ab';
 if (purchase.session_reservation_id,purchase.user_id,purchase.amount_cents,purchase.product_key,purchase.order_type::text)
   is distinct from (reservation.id,reservation.recipient_subject_id,revision.price_ore,'own_session:'||revision.id::text,'own_session'::text)
   then raise exception 'company_purchase_mismatch'; end if;
 if tg_op='INSERT' then
   if new.confirmed_at is not null or new.cancelled_at is not null or new.fulfilled_at is not null or
      reservation.state<>'active' or reservation.expires_at<=clock_timestamp() then raise exception 'company_purchase_invalid'; end if;
 else
   if (old.order_id,old.reservation_id,old.terms_version,old.terms_digest,old.frozen_facts,old.accepted_at)
      is distinct from (new.order_id,new.reservation_id,new.terms_version,new.terms_digest,new.frozen_facts,new.accepted_at)
      or (old.checkout_parameters is not null and (old.checkout_parameters,old.checkout_started_at) is distinct from (new.checkout_parameters,new.checkout_started_at))
      or (old.confirmed_at is not null and (old.confirmed_at,old.confirmed_payment_id) is distinct from (new.confirmed_at,new.confirmed_payment_id))
      or (old.cancelled_at is not null and old.cancelled_at is distinct from new.cancelled_at)
      or (old.fulfilled_at is not null and old.fulfilled_at is distinct from new.fulfilled_at)
      then raise exception 'company_purchase_immutable'; end if;
   if old.confirmed_at is null and new.confirmed_at is not null and (old.cancelled_at is not null or new.cancelled_at is not null
      or reservation.state<>'active' or least(reservation.expires_at,reservation.starts_at)<=clock_timestamp()
      or purchase.status::text<>'paid' or not exists(select from app.payments p where p.id=new.confirmed_payment_id
          and p.order_id=purchase.id and p.status::text='paid' and p.provider='stripe' and p.provider_reference=purchase.stripe_payment_intent
          and p.amount_cents=purchase.amount_cents and p.currency=purchase.currency and p.provider_environment=purchase.provider_environment))
      then raise exception 'company_booking_unproven'; end if;
 end if;
 return new;
end $$;
create trigger company_purchase_guard before insert or update on app.company_session_purchases
 for each row execute function app.company_session_guard_purchase();
create trigger company_purchase_retain before delete on app.company_session_purchases for each row execute function app.dpp_immutable();

create function app.company_session_holds_time(reservation uuid) returns boolean language sql stable set search_path=pg_catalog,app as $$
 select exists(select from app.company_session_purchases where reservation_id=reservation and confirmed_at is not null and cancelled_at is null)
$$;
create function app.company_session_guard_time() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if app.company_session_holds_time(old.id) then raise exception 'company_session_time_held'; end if;
 return new;
end $$;
create trigger company_session_preserve_time before update on app.dpp_reservations for each row execute function app.company_session_guard_time();

create table app.company_session_adjustments (
    id uuid primary key,
    order_id uuid not null references app.company_session_purchases(order_id),
    basis text not null check (basis in ('buyer_cancelled','performer_cancelled','withdrawal','payment_error','late_payment','complaint','dispute')),
    amount_ore integer not null check (amount_ore>0),
    requested_at timestamptz not null default clock_timestamp(),
    provider_ref text unique,
    credited_payment_id uuid unique references app.payments(id),
    review_required boolean not null default false
);
create function app.company_session_guard_adjustment() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare paid app.orders%rowtype; other_ore bigint;
begin
 select * into strict paid from app.orders where id=new.order_id for update;
 if tg_op='UPDATE' and ((new.id,new.order_id,new.basis,new.amount_ore,new.requested_at) is distinct from
       (old.id,old.order_id,old.basis,old.amount_ore,old.requested_at)
       or (old.provider_ref is not null and new.provider_ref is distinct from old.provider_ref)
       or (old.credited_payment_id is not null and new.credited_payment_id is distinct from old.credited_payment_id))
 then raise exception 'company_adjustment_immutable'; end if;
 select coalesce(sum(amount_ore),0) into other_ore from app.company_session_adjustments where order_id=new.order_id and id<>new.id;
 if paid.status::text not in ('paid','refunded') or new.amount_ore+other_ore>paid.amount_cents
 then raise exception 'company_adjustment_exceeds_payment'; end if;
 if new.credited_payment_id is not null and not exists(select from app.payments p where p.id=new.credited_payment_id
     and p.order_id=new.order_id and p.provider='stripe' and p.provider_reference=new.provider_ref and p.status::text='refunded'
     and p.provider_environment=paid.provider_environment and p.currency=paid.currency and p.amount_cents=new.amount_ore)
 then raise exception 'company_refund_unproven'; end if;
 return new;
end $$;
create trigger company_adjustment_guard before insert or update on app.company_session_adjustments for each row execute function app.company_session_guard_adjustment();
create trigger company_adjustment_retain before delete on app.company_session_adjustments for each row execute function app.dpp_immutable();

create table app.company_session_messages (
    id uuid primary key default gen_random_uuid(),
    order_id uuid not null references app.company_session_purchases(order_id),
    occasion text not null,
    document_text text not null check (btrim(document_text)<>''),
    recipient_email text not null check (btrim(recipient_email)<>''),
    created_at timestamptz not null default clock_timestamp(),
    delivered_at timestamptz,
    unique(order_id,occasion)
);
do $permissions$
declare rel text;
begin
 foreach rel in array array['company_session_performers','company_session_publications','company_session_purchases',
                            'company_session_adjustments','company_session_messages'] loop
   execute format('alter table app.%I enable row level security',rel);
   execute format('revoke all on app.%I from public,anon,authenticated,service_role',rel);
 end loop;
end $permissions$;
revoke all on function app.company_session_performer_allowed(uuid),app.company_session_guard_grant(),
 app.company_session_guard_publication(),app.company_session_guard_purchase(),app.company_session_holds_time(uuid),
 app.company_session_guard_time(),app.company_session_guard_adjustment() from public,anon,authenticated,service_role;

create function app.company_session_guard_order() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if tg_op='UPDATE' and old.order_type::text='own_session' and
   (old.order_type,old.session_reservation_id,old.user_id,old.product_key,old.amount_cents,old.currency,old.provider,
    old.provider_environment,old.stripe_customer_id) is distinct from
   (new.order_type,new.session_reservation_id,new.user_id,new.product_key,new.amount_cents,new.currency,new.provider,
    new.provider_environment,new.stripe_customer_id) then raise exception 'company_order_identity_immutable'; end if;
 if new.order_type::text='own_session' and (tg_op='INSERT' or old.order_type::text<>'own_session') then
   if tg_op<>'INSERT' or not exists(select from app.dpp_reservations r join app.dpp_practice_slots sl on sl.id=r.slot_id
     join app.dpp_session_revisions v on v.id=sl.session_revision_id join app.company_session_publications pub on pub.revision_id=v.id
     join app.commerce_products cp on cp.product_key=new.product_key and cp.target_id=v.id and cp.product_type='own_session'
     where r.id=new.session_reservation_id and v.mode='aveli_ab' and r.recipient_subject_id=new.user_id
       and app.company_session_performer_allowed(r.provider_subject_id) and v.price_ore=new.amount_cents
       and r.state='active' and sl.withdrawn_at is null and r.expires_at>clock_timestamp() and new.status='pending')
     then raise exception 'company_order_admission'; end if;
 end if;
 return new;
end $$;
create trigger company_order_guard before insert or update on app.orders for each row execute function app.company_session_guard_order();

create function app.company_session_guard_marketplace_snapshot() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if exists(select from app.dpp_practice_slots sl join app.dpp_session_revisions v on v.id=sl.session_revision_id
    where v.mode='aveli_ab' and (sl.id=new.slot_id or exists(select from app.dpp_reservations r where r.id=new.reservation_id and r.slot_id=sl.id)))
    then raise exception 'company_session_outside_marketplace'; end if;
 return new;
end $$;
create trigger company_snapshot_isolation before insert on app.dpp_price_snapshot for each row execute function app.company_session_guard_marketplace_snapshot();

create function app.company_session_guard_document() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if old.delivered_at is not null or new.delivered_at is null or (to_jsonb(old)-'delivered_at')<>(to_jsonb(new)-'delivered_at') then
 raise exception 'company_document_immutable'; end if;
 return new;
end $$;
create trigger company_document_guard before update on app.company_session_messages for each row execute function app.company_session_guard_document();
create trigger company_document_retain before delete on app.company_session_messages for each row execute function app.dpp_immutable();
revoke all on function app.company_session_guard_order(),app.company_session_guard_marketplace_snapshot(),app.company_session_guard_document()
 from public,anon,authenticated,service_role;

create function app.company_session_guard_offer() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if new.origin='aveli_ab' then
   perform app.dpp_lock_subjects(array[new.provider_subject_id]);
   if not app.company_session_performer_allowed(new.provider_subject_id) then raise exception 'company_performer_ineligible'; end if;
 end if;
 return new;
end $$;
create trigger company_offer_guard before insert on app.dpp_practice_sessions for each row execute function app.company_session_guard_offer();
revoke all on function app.company_session_guard_offer() from public,anon,authenticated,service_role;
