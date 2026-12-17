alter table app.gift_cards add column card_number smallint not null default 1 check (card_number between 1 and 3);
alter table app.gift_card_course_grants add column card_number smallint not null default 1;
alter table app.gift_card_course_terms drop constraint gift_card_course_terms_order_id_fkey;
alter table app.gift_card_course_grants drop constraint gift_card_course_grants_order_id_fkey;
alter table app.gift_cards drop constraint gift_cards_pkey,
  add primary key (order_id,card_number);
alter table app.gift_card_course_terms
  add column card_number smallint not null default 1 check (card_number=1),
  add foreign key (order_id,card_number) references app.gift_cards(order_id,card_number) on delete restrict;
alter table app.gift_card_course_grants drop constraint gift_card_course_grants_pkey,
  add primary key (order_id,card_number,course_id),
  add foreign key (order_id,card_number) references app.gift_cards(order_id,card_number) on delete restrict;
create unique index gift_card_order_recipient_idx on app.gift_cards(order_id,recipient_user_id)
  where recipient_user_id is not null;

alter table app.education_membership_credits add column gift_card_number smallint
  check (gift_card_number in (2,3) and kind='grant'),
  add foreign key (order_id,gift_card_number) references app.gift_cards(order_id,card_number) on delete restrict;
drop index app.education_credit_order_grant_idx;
create unique index education_credit_order_grant_idx on app.education_membership_credits(order_id,component,coalesce(gift_card_number,1))
  where kind='grant';

drop trigger gift_cards_freeze_courses on app.gift_cards;
create trigger gift_cards_freeze_courses after insert on app.gift_cards
  for each row when (new.card_number=1) execute function app.freeze_gift_card_courses();

create or replace function app.guard_gift_card_history() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
begin
  if tg_op='DELETE' then
    raise exception 'gift_card_history_immutable' using errcode='23514';
  end if;
  if tg_table_name in ('gift_card_course_grants','gift_card_course_terms') then
    raise exception 'gift_card_history_immutable' using errcode='23514';
  end if;
  if row(new.card_number,new.order_id,new.buyer_user_id,new.request_id,new.kind,new.product_id,new.title,new.course_ids,
      new.course_slug,new.included_membership_months,new.terms_hash,new.frozen_terms,new.created_at)
    is distinct from row(old.card_number,old.order_id,old.buyer_user_id,old.request_id,old.kind,old.product_id,old.title,old.course_ids,
      old.course_slug,old.included_membership_months,old.terms_hash,old.frozen_terms,old.created_at)
  then raise exception 'gift_card_terms_immutable' using errcode='23514'; end if;
  if old.checkout_started_at is not null and
    row(new.checkout_started_at,new.checkout_parameters) is distinct from row(old.checkout_started_at,old.checkout_parameters)
  then raise exception 'gift_card_checkout_immutable' using errcode='23514'; end if;
  if old.issued_at is not null and
    row(new.issued_at,new.expires_at,new.code_hash,new.code_ciphertext) is distinct from row(old.issued_at,old.expires_at,old.code_hash,old.code_ciphertext)
  then raise exception 'gift_card_issuance_immutable' using errcode='23514'; end if;
  if old.redeemed_at is not null and
    row(new.redeemed_at,new.recipient_user_id,new.membership_credit_id,new.redemption_receipt)
      is distinct from row(old.redeemed_at,old.recipient_user_id,old.membership_credit_id,old.redemption_receipt)
  then raise exception 'gift_card_recipient_immutable' using errcode='23514'; end if;
  if new.status<>old.status and not (
    (old.status in ('pending','failed') and new.status in ('issued','failed','refunded','review'))
    or (old.status='issued' and new.status in ('redeemed','refunded','review'))
    or (old.status='redeemed' and new.status in ('refunded','review'))
    or (old.status='review' and new.status='refunded'))
  then raise exception 'gift_card_invalid_transition' using errcode='23514'; end if;
  return new;
end;
$$;

create or replace function app.guard_gift_card_order_pair() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
declare v_id uuid; v_order app.orders%rowtype; v_gift app.gift_cards%rowtype; v_count integer; v_quantity integer; v_hash text;
begin
  if tg_table_name='orders' then v_id:=new.id; else v_id:=new.order_id; end if;
  select * into v_order from app.orders where id=v_id;
  select terms_hash, coalesce((frozen_terms->>'card_quantity')::integer,1)
    into v_hash,v_quantity from app.gift_cards where order_id=v_id and card_number=1;
  if v_order.order_type::text<>'gift_card' and v_hash is null then return null; end if;
  if v_quantity is null or v_quantity not in (1,3) or
    (select count(*) from app.gift_cards where order_id=v_id)<>v_quantity then
    raise exception 'gift_card_count_mismatch' using errcode='23514';
  end if;
  for v_gift in select * from app.gift_cards where order_id=v_id loop
    if v_gift.terms_hash<>v_hash or v_gift.card_number>v_quantity
      or (v_quantity=3 and (jsonb_typeof(v_gift.frozen_terms->'unit_amount_cents') is distinct from 'number' or
        (v_gift.frozen_terms->>'unit_amount_cents')::bigint*2<>v_order.amount_cents))
      or v_order.id is null or v_gift.order_id is null
      or v_order.order_type::text<>'gift_card' or v_order.user_id<>v_gift.buyer_user_id
      or v_order.course_id is not null or v_order.bundle_id is not null or v_order.special_offer_id is not null
      or v_order.amount_cents<=0 or v_order.currency<>'sek'
      or v_gift.frozen_terms->>'version' is distinct from 'gift_card_v1'
      or v_gift.frozen_terms->>'kind' is distinct from v_gift.kind
      or v_gift.frozen_terms->>'product_id' is distinct from v_gift.product_id
      or v_gift.frozen_terms->>'title' is distinct from v_gift.title
      or v_gift.frozen_terms->'course_ids' is distinct from to_jsonb(v_gift.course_ids)
      or v_gift.frozen_terms->>'course_slug' is distinct from v_gift.course_slug
      or v_gift.frozen_terms->'included_membership_months' is distinct from to_jsonb(v_gift.included_membership_months)
      or v_gift.frozen_terms->'amount_cents' is distinct from to_jsonb(v_order.amount_cents)
      or v_gift.frozen_terms->>'currency' is distinct from v_order.currency
      or v_gift.terms_hash is distinct from encode(sha256(convert_to(app.education_canonical_json(v_gift.frozen_terms),'UTF8')),'hex')
      or cardinality(v_gift.course_ids)<>(select count(distinct c) from unnest(v_gift.course_ids) c)
      or exists(select 1 from unnest(v_gift.course_ids) c where not exists(select 1 from app.courses where id=c))
      or v_gift.course_ids is distinct from (select array_agg(t.course_id order by t.position)
        from app.gift_card_course_terms t where t.order_id=v_id)
    then raise exception 'gift_card_order_terms_mismatch' using errcode='23514'; end if;
    if v_gift.status in ('issued','redeemed') and not app.gift_card_exact_payment(v_id) then
      raise exception 'gift_card_verified_payment_required' using errcode='23514';
    end if;
    if v_gift.redeemed_at is not null then
      select count(*) into v_count from app.gift_card_course_grants g
        where g.order_id=v_id and g.card_number=v_gift.card_number and g.recipient_user_id=v_gift.recipient_user_id
          and g.course_id=any(v_gift.course_ids);
      if v_count<>cardinality(v_gift.course_ids)
        or exists(select 1 from app.gift_card_course_grants g where g.order_id=v_id and g.card_number=v_gift.card_number
          and (g.recipient_user_id<>v_gift.recipient_user_id or not(g.course_id=any(v_gift.course_ids))))
        or (v_gift.included_membership_months>0 and not exists(
          select 1 from app.education_membership_credits c where c.id=v_gift.membership_credit_id
            and c.order_id=v_id and coalesce(c.gift_card_number,1)=v_gift.card_number and c.user_id=v_gift.recipient_user_id and c.kind='grant'
            and c.months=v_gift.included_membership_months and c.training_start=v_gift.redeemed_at))
      then raise exception 'gift_card_atomic_redemption_required' using errcode='23514'; end if;
    elsif exists(select 1 from app.gift_card_course_grants where order_id=v_id and card_number=v_gift.card_number) then
      raise exception 'gift_card_grant_without_redemption' using errcode='23514';
    end if;
  end loop;
  return null;
end;
$$;

create table app.gift_card_mail (
  order_id uuid not null references app.orders(id) on delete restrict,
  card_number smallint not null check (card_number between 0 and 3),
  destination text not null,
  state text not null default 'queued' check (state in ('queued','sent','unavailable')),
  attempts integer not null default 0,
  next_attempt_at timestamptz not null default clock_timestamp(),
  first_attempt_at timestamptz,
  primary key (order_id,card_number)
);
create index gift_card_mail_queue_idx on app.gift_card_mail(next_attempt_at) where state='queued';
alter table app.gift_card_mail owner to postgres;
alter table app.gift_card_mail enable row level security;
revoke all on app.gift_card_mail from public,anon,authenticated,service_role;
