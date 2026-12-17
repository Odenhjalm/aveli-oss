create table app.company_session_payment_evidence (
    order_id uuid primary key references app.company_session_purchases(order_id),
    payment_id uuid not null unique references app.payments(id),
    reservation_id uuid not null unique references app.dpp_reservations(id),
    provider_event_id text not null unique references app.payment_events(event_id)
        deferrable initially deferred,
    provider_paid_at timestamptz not null,
    recorded_at timestamptz not null default clock_timestamp(),
    check (btrim(provider_event_id) <> ''),
    check (provider_paid_at <= recorded_at)
);
alter table app.company_session_payment_evidence enable row level security;
revoke all on app.company_session_payment_evidence from public, anon, authenticated, service_role;

create function app.company_session_recovery_available(target_order uuid)
returns boolean language sql stable set search_path = pg_catalog, app as $$
 select exists (
    select from app.company_session_purchases p
    join app.orders o on o.id = p.order_id
    join app.dpp_reservations r on r.id = p.reservation_id
    where p.order_id = target_order and o.order_type::text = 'own_session'
      and o.status::text = 'paid' and o.provider = 'stripe'
      and p.confirmed_at is null and p.cancelled_at is null
      and p.fulfilled_at is null and p.review_reason is null
      and r.state = 'active' and r.terminal_at is null
      and r.expires_at <= clock_timestamp() and r.starts_at > clock_timestamp()
      and app.dpp_subject_active(r.provider_subject_id)
      and app.dpp_subject_active(r.recipient_subject_id)
      and (select count(*) = 2 and bool_and(
            c.subject_id in (r.provider_subject_id, r.recipient_subject_id)
            and (c.starts_at, c.ends_at) = (r.starts_at, r.ends_at)
            and c.booking_id is null)
           from app.dpp_participant_time_claims c
           where c.reservation_id = r.id and c.active)
      and not exists (
          select from app.dpp_participant_time_claims c
          where c.active and c.subject_id in (r.provider_subject_id, r.recipient_subject_id)
            and c.reservation_id is distinct from r.id
            and tstzrange(c.starts_at, c.ends_at, '[)') && tstzrange(r.starts_at, r.ends_at, '[)')
      )
      and not exists (
          select from app.dpp_paid_booking b
          join app.dpp_price_snapshot s using (reservation_id)
          where b.reservation_id <> r.id
            and (s.seller in (r.provider_subject_id, r.recipient_subject_id)
                 or s.buyer in (r.provider_subject_id, r.recipient_subject_id))
            and tstzrange(s.start_at, s.end_at, '[)') && tstzrange(r.starts_at, r.ends_at, '[)')
            and not exists(select from app.dpp_booking_adjustment a
                           where a.booking_id = b.id and a.event_kind = 'refund')
            and not exists(select from app.dpp_refund_requests q where q.booking_id = b.id)
            and not exists(select from app.dpp_session_disputes d
                           join app.dpp_dispute_outcomes x using (dispute_ref)
                           where d.booking_id = b.id and x.outcome = 'lost'
                             and x.credited_ore >= s.gross_ore)
      )
      and not exists (
          select from app.company_session_breaks b
          where b.performer_user_id = r.provider_subject_id and b.withdrawn_at is null
            and tstzrange(b.starts_at, b.ends_at, '[)') && tstzrange(r.starts_at, r.ends_at, '[)')
      )
      and not exists(select from app.company_session_adjustments a where a.order_id = o.id)
      and not exists(select from app.payments x where x.order_id = o.id and x.status::text = 'refunded')
 )
$$;

create function app.company_session_guard_payment_evidence() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
declare
    reservation app.dpp_reservations%rowtype;
    purchase app.company_session_purchases%rowtype;
    sale app.orders%rowtype;
    payment app.payments%rowtype;
begin
    if tg_op <> 'INSERT' then
        raise exception 'company_payment_evidence_immutable';
    end if;
    select r.* into strict reservation from app.dpp_reservations r
        join app.company_session_purchases p on p.reservation_id = r.id
        where p.order_id = new.order_id;
    perform app.dpp_lock_subjects(array[reservation.provider_subject_id, reservation.recipient_subject_id]);
    select * into strict reservation from app.dpp_reservations where id = reservation.id for update;
    select * into strict sale from app.orders where id = new.order_id for update;
    select * into strict purchase from app.company_session_purchases where order_id = new.order_id for update;
    select * into strict payment from app.payments where id = new.payment_id for share;
    new.recorded_at := clock_timestamp();
    if not app.company_session_recovery_available(new.order_id)
       or new.reservation_id <> reservation.id
       or new.provider_paid_at < reservation.reserved_at
       or new.provider_paid_at >= reservation.expires_at
       or new.provider_paid_at > new.recorded_at
       or (payment.order_id, payment.provider, payment.status::text,
           payment.provider_reference, payment.amount_cents, payment.currency,
           payment.provider_environment, payment.provider_event_id)
          is distinct from
          (sale.id, 'stripe'::text, 'paid'::text, sale.stripe_payment_intent,
           sale.amount_cents, sale.currency, sale.provider_environment, new.provider_event_id)
       or sale.stripe_payment_intent is null
       or sale.stripe_checkout_id is null
       or purchase.checkout_parameters is null
       or purchase.frozen_facts->>'account' is null
    then
        raise exception 'company_payment_evidence_unproven';
    end if;
    return new;
end $$;
create trigger company_payment_evidence_guard
    before insert or update or delete on app.company_session_payment_evidence
    for each row execute function app.company_session_guard_payment_evidence();

create function app.company_session_verify_payment_event() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
declare
    event app.payment_events%rowtype;
    sale app.orders%rowtype;
    purchase app.company_session_purchases%rowtype;
    body jsonb;
begin
    select * into strict event from app.payment_events where event_id = new.provider_event_id;
    select * into strict sale from app.orders where id = new.order_id;
    select * into strict purchase from app.company_session_purchases where order_id = new.order_id;
    body := event.payload->'data'->'object';
    if event.source <> 'stripe'
       or event.payload->>'id' is distinct from new.provider_event_id
       or coalesce(event.event_type,'') not in ('checkout.session.completed', 'checkout.session.async_payment_succeeded')
       or jsonb_typeof(event.payload->'created') is distinct from 'number'
       or (event.payload->>'created') !~ '^[0-9]+$'
       or event.payload->'livemode' is distinct from to_jsonb(sale.provider_environment = 'live')
       or (event.payload->>'account' is not null
           and event.payload->>'account' is distinct from purchase.frozen_facts->>'account')
       or body->>'id' is distinct from sale.stripe_checkout_id
       or body->>'mode' is distinct from 'payment'
       or body->>'status' is distinct from 'complete'
       or body->>'payment_status' is distinct from 'paid'
       or body->'livemode' is distinct from to_jsonb(sale.provider_environment = 'live')
       or body->>'payment_intent' is distinct from sale.stripe_payment_intent
       or body->>'customer' is distinct from sale.stripe_customer_id
       or body->>'client_reference_id' is distinct from sale.id::text
       or body->'metadata' is distinct from purchase.checkout_parameters->'metadata'
       or body->>'currency' is distinct from sale.currency
       or body->'amount_total' is distinct from to_jsonb(sale.amount_cents)
       or purchase.confirmed_payment_id is distinct from new.payment_id
       or purchase.confirmed_at is null or purchase.confirmed_at < new.recorded_at
    then
        raise exception 'company_payment_event_unproven';
    end if;
    if to_timestamp((event.payload->>'created')::double precision) <> new.provider_paid_at then
        raise exception 'company_payment_event_time_mismatch';
    end if;
    return new;
end $$;
create constraint trigger company_payment_evidence_event
    after insert on app.company_session_payment_evidence
    deferrable initially deferred
    for each row execute function app.company_session_verify_payment_event();

do $delayed_payment$
declare
    definition text := pg_get_functiondef('app.company_session_guard_purchase()'::regprocedure);
    prior constant text := $p$or reservation.state<>'active' or least(reservation.expires_at,reservation.starts_at)<=clock_timestamp()$p$;
    revised constant text := $p$or reservation.state<>'active' or reservation.starts_at<=clock_timestamp()
      or (reservation.expires_at<=clock_timestamp() and not (
          app.company_session_recovery_available(new.order_id)
          and exists(select from app.company_session_payment_evidence e
              where e.order_id=new.order_id and e.reservation_id=reservation.id
                and e.payment_id=new.confirmed_payment_id
                and e.provider_paid_at>=reservation.reserved_at and e.provider_paid_at<reservation.expires_at)
      ))$p$;
begin
    if length(definition)-length(replace(definition,prior,'')) <> length(prior) then
        raise exception 'unexpected company purchase guard predecessor';
    end if;
    execute replace(definition,prior,revised);
end;
$delayed_payment$;

create function app.company_session_contact_retained(target_order uuid)
returns boolean language sql stable set search_path = pg_catalog, app as $$
 select exists (
    select from app.company_session_purchases p
    join app.orders o on o.id = p.order_id
    join app.dpp_reservations r on r.id = p.reservation_id
    where p.order_id = target_order and p.checkout_started_at is not null
      and p.confirmed_at is null and p.cancelled_at is null and p.fulfilled_at is null
      and o.status::text in ('pending','paid')
      and r.state in ('active','expired') and r.ends_at > clock_timestamp()
      and app.dpp_subject_active(r.provider_subject_id)
      and app.dpp_subject_active(r.recipient_subject_id)
 )
$$;

create or replace function app.company_contact_reservation_end() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
begin
    delete from app.company_session_contacts c using app.company_session_purchases p
        where p.reservation_id = new.id and c.order_id = p.order_id
          and not app.company_session_contact_retained(p.order_id);
    return new;
end $$;

revoke all on function app.company_session_recovery_available(uuid),
    app.company_session_contact_retained(uuid),
    app.company_session_guard_payment_evidence(), app.company_session_verify_payment_event()
    from public, anon, authenticated, service_role;
