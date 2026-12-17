alter type app.order_type add value if not exists 'gift_card';

alter table app.orders drop constraint orders_target_by_type_check;
alter table app.orders add constraint orders_target_by_type_check check (
  (order_type::text = 'one_off' and course_id is not null and bundle_id is null and special_offer_id is null)
  or (order_type::text = 'bundle' and bundle_id is not null and course_id is null and special_offer_id is null)
  or (order_type::text = 'subscription' and course_id is null and bundle_id is null and special_offer_id is null)
  or (order_type::text = 'special_offer' and special_offer_id is not null and course_id is null and bundle_id is null)
  or (order_type::text = 'gift_card' and course_id is null and bundle_id is null and special_offer_id is null)
);

create table app.gift_cards (
  order_id uuid primary key references app.orders(id) on delete restrict,
  buyer_user_id uuid not null references app.auth_subjects(user_id) on delete restrict,
  request_id uuid not null,
  kind text not null check (kind in ('course','special_offer')),
  product_id text not null check (length(btrim(product_id)) between 1 and 255),
  title text not null check (length(btrim(title)) between 1 and 500),
  course_ids uuid[] not null check (cardinality(course_ids)>0 and array_position(course_ids,null) is null),
  course_slug text,
  included_membership_months smallint not null,
  terms_hash text not null check (terms_hash ~ '^[0-9a-f]{64}$'),
  frozen_terms jsonb not null check (jsonb_typeof(frozen_terms)='object'),
  status text not null default 'pending'
    check (status in ('pending','issued','redeemed','failed','refunded','review')),
  code_hash text unique check (code_hash ~ '^[0-9a-f]{64}$'),
  code_ciphertext text,
  checkout_started_at timestamptz,
  checkout_parameters jsonb check (checkout_parameters is null or jsonb_typeof(checkout_parameters)='object'),
  issued_at timestamptz,
  expires_at timestamptz,
  redeemed_at timestamptz,
  recipient_user_id uuid references app.auth_subjects(user_id) on delete restrict,
  membership_credit_id uuid references app.education_membership_credits(id) on delete restrict,
  redemption_receipt jsonb check (redemption_receipt is null or jsonb_typeof(redemption_receipt)='object'),
  created_at timestamptz not null default clock_timestamp(),
  updated_at timestamptz not null default clock_timestamp(),
  unique(buyer_user_id,request_id),
  check ((kind='course' and cardinality(course_ids)=1 and included_membership_months=0 and course_slug is not null)
    or (kind='special_offer' and included_membership_months in (9,12))),
  check ((checkout_started_at is null)=(checkout_parameters is null)),
  check ((issued_at is null)=(expires_at is null)),
  check ((issued_at is null)=(code_hash is null)),
  check ((code_hash is null)=(code_ciphertext is null)),
  check (code_ciphertext is null or length(code_ciphertext)>50),
  check (issued_at is null or expires_at=((issued_at at time zone 'UTC') + interval '12 months') at time zone 'UTC'),
  check ((redeemed_at is null)=(recipient_user_id is null)),
  check ((redeemed_at is null)=(redemption_receipt is null)),
  check (redeemed_at is null or (issued_at is not null and redeemed_at>=issued_at and redeemed_at<expires_at)),
  check (status not in ('issued','redeemed') or issued_at is not null),
  check (status<>'redeemed' or redeemed_at is not null),
  check (redeemed_at is null or status in ('redeemed','refunded','review')),
  check (membership_credit_id is null or (redeemed_at is not null and included_membership_months>0))
);
create index gift_cards_buyer_created_idx on app.gift_cards(buyer_user_id,created_at);
create index gift_cards_recipient_idx on app.gift_cards(recipient_user_id) where recipient_user_id is not null;

create table app.gift_card_course_terms (
  order_id uuid not null references app.gift_cards(order_id) on delete restrict,
  course_id uuid not null references app.courses(id) on delete restrict,
  position integer not null check (position>0),
  primary key(order_id,course_id),
  unique(order_id,position)
);
create index gift_card_course_terms_course_idx on app.gift_card_course_terms(course_id);

create function app.freeze_gift_card_courses() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
begin
  insert into app.gift_card_course_terms(order_id,course_id,position)
    select new.order_id,c.id,c.position from unnest(new.course_ids) with ordinality as c(id,position);
  return null;
end;
$$;
create trigger gift_cards_freeze_courses after insert on app.gift_cards
  for each row execute function app.freeze_gift_card_courses();

create table app.gift_card_course_grants (
  order_id uuid not null references app.gift_cards(order_id) on delete restrict,
  recipient_user_id uuid not null references app.auth_subjects(user_id) on delete restrict,
  course_id uuid not null references app.courses(id) on delete restrict,
  enrollment_id uuid not null,
  created boolean not null,
  created_at timestamptz not null default clock_timestamp(),
  primary key(order_id,course_id)
);
create index gift_card_grants_recipient_idx on app.gift_card_course_grants(recipient_user_id,course_id);
create index gift_card_grants_enrollment_idx on app.gift_card_course_grants(enrollment_id);

create function app.gift_card_exact_payment(p_order_id uuid) returns boolean
language sql stable security invoker set search_path=pg_catalog,app as $$
  select coalesce((select
    o.order_type::text='gift_card' and o.status::text='paid'
    and o.amount_cents>0 and o.currency='sek'
    and o.provider='stripe' and o.provider_environment in ('test','live')
    and o.provider_payment_reference=o.stripe_payment_intent
    and o.provider_customer_id=o.stripe_customer_id
    and o.stripe_payment_intent ~ '^pi_[A-Za-z0-9]+$'
    and o.stripe_checkout_id ~ '^cs_[A-Za-z0-9_]+$'
    and o.provider_checkout_id=o.stripe_checkout_id
    and o.stripe_subscription_id is null and o.provider_subscription_id is null
    and (select count(*)=1 from app.stripe_customers c
      where c.customer_id=o.stripe_customer_id and c.user_id=o.user_id)
    and (select count(*)=1 from app.stripe_customers c where c.customer_id=o.stripe_customer_id)
    and (select count(*)=1 from app.payments p where p.order_id=o.id and p.status::text='paid')
    and (select count(*)=1 from app.payments p where p.order_id=o.id
      and p.status::text='paid' and p.provider='stripe'
      and p.provider_environment=o.provider_environment
      and p.provider_reference=o.provider_payment_reference
      and p.amount_cents=o.amount_cents and p.currency=o.currency)
    and not exists(select 1 from app.payments p where p.order_id=o.id and p.status::text='refunded')
    from app.orders o where o.id=p_order_id),false);
$$;

create function app.guard_gift_card_order_history() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
begin
  if old.order_type::text='gift_card' or new.order_type::text='gift_card' then
    if row(new.id,new.user_id,new.order_type,new.course_id,new.bundle_id,new.special_offer_id,new.amount_cents,new.currency)
      is distinct from row(old.id,old.user_id,old.order_type,old.course_id,old.bundle_id,old.special_offer_id,old.amount_cents,old.currency)
    then raise exception 'gift_card_order_immutable' using errcode='23514'; end if;
    if exists(select 1 from app.gift_cards where order_id=old.id and issued_at is not null)
      and row(new.stripe_checkout_id,new.stripe_payment_intent,new.stripe_customer_id,new.stripe_subscription_id,
        new.provider,new.provider_environment,new.provider_checkout_id,new.provider_payment_reference,new.provider_customer_id,new.provider_subscription_id)
      is distinct from row(old.stripe_checkout_id,old.stripe_payment_intent,old.stripe_customer_id,old.stripe_subscription_id,
        old.provider,old.provider_environment,old.provider_checkout_id,old.provider_payment_reference,old.provider_customer_id,old.provider_subscription_id)
    then raise exception 'gift_card_payment_identity_immutable' using errcode='23514'; end if;
  end if;
  return new;
end;
$$;
create trigger gift_card_order_history before update on app.orders
  for each row execute function app.guard_gift_card_order_history();

create function app.guard_gift_card_grant_insert() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
begin
  if not exists(select 1 from app.course_enrollments e where e.id=new.enrollment_id
    and e.user_id=new.recipient_user_id and e.course_id=new.course_id
    and (not new.created or e.source::text='purchase'))
  then raise exception 'gift_card_enrollment_mismatch' using errcode='23514'; end if;
  return new;
end;
$$;
create trigger gift_card_grant_enrollment before insert on app.gift_card_course_grants
  for each row execute function app.guard_gift_card_grant_insert();

create function app.guard_gift_card_history() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
begin
  if tg_op='DELETE' then
    raise exception 'gift_card_history_immutable' using errcode='23514';
  end if;
  if tg_table_name in ('gift_card_course_grants','gift_card_course_terms') then
    raise exception 'gift_card_history_immutable' using errcode='23514';
  end if;
  if row(new.order_id,new.buyer_user_id,new.request_id,new.kind,new.product_id,new.title,new.course_ids,
      new.course_slug,new.included_membership_months,new.terms_hash,new.frozen_terms,new.created_at)
    is distinct from row(old.order_id,old.buyer_user_id,old.request_id,old.kind,old.product_id,old.title,old.course_ids,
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
create trigger gift_cards_immutable_history before update or delete on app.gift_cards
  for each row execute function app.guard_gift_card_history();
create trigger gift_card_grants_immutable_history before update or delete on app.gift_card_course_grants
  for each row execute function app.guard_gift_card_history();
create trigger gift_card_course_terms_immutable_history before update or delete on app.gift_card_course_terms
  for each row execute function app.guard_gift_card_history();

create function app.guard_gift_card_order_pair() returns trigger
language plpgsql security invoker set search_path=pg_catalog,app as $$
declare v_id uuid; v_order app.orders%rowtype; v_gift app.gift_cards%rowtype; v_count integer;
begin
  if tg_table_name='orders' then v_id:=new.id; else v_id:=new.order_id; end if;
  select * into v_order from app.orders where id=v_id;
  select * into v_gift from app.gift_cards where order_id=v_id;
  if v_order.order_type::text<>'gift_card' and v_gift.order_id is null then return null; end if;
  if v_order.id is null or v_gift.order_id is null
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
      where g.order_id=v_id and g.recipient_user_id=v_gift.recipient_user_id
        and g.course_id=any(v_gift.course_ids);
    if v_count<>cardinality(v_gift.course_ids)
      or exists(select 1 from app.gift_card_course_grants g where g.order_id=v_id
        and (g.recipient_user_id<>v_gift.recipient_user_id or not(g.course_id=any(v_gift.course_ids))))
      or (v_gift.included_membership_months>0 and not exists(
        select 1 from app.education_membership_credits c where c.id=v_gift.membership_credit_id
          and c.order_id=v_id and c.user_id=v_gift.recipient_user_id and c.kind='grant'
          and c.months=v_gift.included_membership_months and c.training_start=v_gift.redeemed_at))
    then raise exception 'gift_card_atomic_redemption_required' using errcode='23514'; end if;
  elsif exists(select 1 from app.gift_card_course_grants where order_id=v_id) then
    raise exception 'gift_card_grant_without_redemption' using errcode='23514';
  end if;
  return null;
end;
$$;
create constraint trigger gift_card_order_pair after insert or update on app.orders
  deferrable initially deferred for each row execute function app.guard_gift_card_order_pair();
create constraint trigger gift_card_terms_pair after insert or update on app.gift_cards
  deferrable initially deferred for each row execute function app.guard_gift_card_order_pair();
create constraint trigger gift_card_grant_pair after insert on app.gift_card_course_grants
  deferrable initially deferred for each row execute function app.guard_gift_card_order_pair();
create constraint trigger gift_card_course_terms_pair after insert on app.gift_card_course_terms
  deferrable initially deferred for each row execute function app.guard_gift_card_order_pair();

create function app.lock_gift_card_for_redemption(p_code_hash text,p_user_id uuid)
returns setof app.gift_cards
language plpgsql security invoker set search_path=pg_catalog,app as $$
declare v_id uuid; v_gift app.gift_cards%rowtype;
begin
  if p_code_hash is null or p_code_hash !~ '^[0-9a-f]{64}$' or p_user_id is null then
    raise exception 'gift_card_invalid_code' using errcode='P0001';
  end if;
  if not exists(select 1 from app.auth_subjects s join auth.users u on u.id=s.user_id
    where s.user_id=p_user_id and s.deletion_state='active' and not s.deletion_review_required
      and s.tombstoned_at is null and s.anonymized_at is null and s.deletion_requested_at is null)
  then raise exception 'gift_card_recipient_unavailable' using errcode='P0001'; end if;
  select order_id into v_id from app.gift_cards where code_hash=p_code_hash;
  if v_id is null then raise exception 'gift_card_invalid_code' using errcode='P0001'; end if;
  perform 1 from app.orders where id=v_id for update;
  select * into v_gift from app.gift_cards where order_id=v_id and code_hash=p_code_hash for update;
  if v_gift.status='redeemed' then
    if v_gift.recipient_user_id=p_user_id then return next v_gift; return; end if;
    raise exception 'gift_card_already_redeemed' using errcode='P0001';
  end if;
  if v_gift.status<>'issued' or not app.gift_card_exact_payment(v_id) then
    raise exception 'gift_card_unavailable' using errcode='P0001';
  end if;
  if clock_timestamp()>=v_gift.expires_at then
    raise exception 'gift_card_expired' using errcode='P0001';
  end if;
  return next v_gift;
end;
$$;

alter table app.gift_cards owner to postgres;
alter table app.gift_card_course_grants owner to postgres;
alter table app.gift_card_course_terms owner to postgres;
alter function app.freeze_gift_card_courses() owner to postgres;
alter function app.gift_card_exact_payment(uuid) owner to postgres;
alter function app.guard_gift_card_history() owner to postgres;
alter function app.guard_gift_card_order_history() owner to postgres;
alter function app.guard_gift_card_grant_insert() owner to postgres;
alter function app.guard_gift_card_order_pair() owner to postgres;
alter function app.lock_gift_card_for_redemption(text,uuid) owner to postgres;
alter table app.gift_cards enable row level security;
alter table app.gift_card_course_grants enable row level security;
alter table app.gift_card_course_terms enable row level security;
revoke all on app.gift_cards,app.gift_card_course_grants,app.gift_card_course_terms from public,anon,authenticated,service_role;
revoke all on function app.freeze_gift_card_courses(),app.gift_card_exact_payment(uuid),app.guard_gift_card_history(),
  app.guard_gift_card_order_history(),app.guard_gift_card_grant_insert(),
  app.guard_gift_card_order_pair(),app.lock_gift_card_for_redemption(text,uuid)
  from public,anon,authenticated,service_role;
