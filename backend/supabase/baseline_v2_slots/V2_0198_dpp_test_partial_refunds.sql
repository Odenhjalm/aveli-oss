alter table app.dpp_booking_adjustment
    add column partial_sequence integer not null default 0,
    add constraint dpp_adjustment_partial_scope check (
        partial_sequence = 0 or (partial_sequence > 0 and mode = 'test'
            and event_kind in ('refund','entitlement_and_fee_cancelled'))),
    drop constraint dpp_booking_adjustment_amount_ore_check,
    add constraint dpp_adjustment_positive_amount check (
        amount_ore > 0 or (amount_ore = 0 and partial_sequence > 0
            and event_kind = 'entitlement_and_fee_cancelled' and fee_ore > 0)),
    drop constraint dpp_booking_adjustment_booking_id_event_kind_key;
create unique index dpp_adjustment_booking_leg_sequence on app.dpp_booking_adjustment
    (booking_id,event_kind,greatest(1,partial_sequence));

drop trigger dpp_adjustment_admission on app.dpp_booking_adjustment;
create trigger dpp_adjustment_admission before insert on app.dpp_booking_adjustment
    for each row when (new.partial_sequence=0) execute function app.dpp_check_booking_adjustment();

create function app.dpp_check_test_partial_adjustment() returns trigger
language plpgsql set search_path=pg_catalog as $$
declare basis record; history record; refunded app.dpp_booking_adjustment; credit app.dpp_booking_adjustment;
    seller_delta bigint;
begin
    select s.gross_ore,s.seller_ore,c.verified_at into strict basis
      from app.dpp_paid_booking b join app.dpp_price_snapshot s using(reservation_id)
      join app.dpp_verified_charge c using(reservation_id)
      where b.id=new.booking_id and b.reservation_id=new.reservation_id and s.mode='test' for update of b;
    if new.evidence_ref=new.payment_evidence_ref or new.booked_on<(basis.verified_at at time zone 'Europe/Stockholm')::date
        or new.booked_on>(clock_timestamp() at time zone 'Europe/Stockholm')::date then
        raise exception 'partial_date_or_source_invalid';
    end if;
    select coalesce(max(partial_sequence),0) as last_seq,coalesce(sum(amount_ore),0) as total,
           max(booked_on) as last_day into history from app.dpp_booking_adjustment
      where booking_id=new.booking_id and event_kind='refund' and partial_sequence>0;
    if new.event_kind='refund' then
        if new.partial_sequence<>history.last_seq+1 or new.amount_ore+history.total>basis.gross_ore
            or new.parent_ref<>new.payment_evidence_ref or new.booked_on<history.last_day then
            raise exception 'partial_refund_mismatch';
        end if;
    else
        select * into strict refunded from app.dpp_booking_adjustment where booking_id=new.booking_id
            and event_kind='refund' and partial_sequence=new.partial_sequence;
        select * into strict credit from app.dpp_booking_adjustment where booking_id=new.booking_id
            and event_kind='credited';
        select coalesce(sum(amount_ore),0) as total into history from app.dpp_booking_adjustment
            where booking_id=new.booking_id and event_kind='refund' and partial_sequence<new.partial_sequence;
        seller_delta := div((history.total+refunded.amount_ore)*basis.seller_ore,basis.gross_ore)
                        - div(history.total*basis.seller_ore,basis.gross_ore);
        if new.parent_ref<>credit.evidence_ref or credit.amount_ore<>basis.seller_ore or credit.tax_ore<>0
            or new.booked_on<greatest(credit.booked_on,refunded.booked_on)
            or new.amount_ore<>seller_delta or new.fee_ore<>refunded.amount_ore-seller_delta or new.tax_ore<>0 then
            raise exception 'partial_allocation_mismatch';
        end if;
    end if;
    return new;
end $$;
create trigger dpp_test_partial_admission before insert on app.dpp_booking_adjustment
    for each row when (new.partial_sequence>0) execute function app.dpp_check_test_partial_adjustment();
revoke all on function app.dpp_check_test_partial_adjustment() from public,anon,authenticated,service_role;
