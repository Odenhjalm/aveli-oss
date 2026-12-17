alter table app.special_offers
  add column terms_version text,
  add column education_duration_months smallint,
  add column included_membership_months smallint,
  add constraint special_offers_education_terms_check check (
    (terms_version is null and education_duration_months is null and included_membership_months is null)
    or (terms_version is not null and terms_version = 'education_package_v3'
        and education_duration_months is not null and education_duration_months in (9,12)
        and included_membership_months is not null and included_membership_months = education_duration_months)
  );

create function app.education_canonical_json(p_value jsonb) returns text
language plpgsql immutable strict set search_path = pg_catalog, app as $$
declare v_type text := jsonb_typeof(p_value); v_result text;
begin
  case v_type
    when 'object' then
      select '{' || coalesce(string_agg(to_jsonb(key)::text || ':' || app.education_canonical_json(value), ',' order by key collate "C"), '') || '}'
        into v_result from jsonb_each(p_value);
    when 'array' then
      select '[' || coalesce(string_agg(app.education_canonical_json(value), ',' order by position), '') || ']'
        into v_result from jsonb_array_elements(p_value) with ordinality as a(value,position);
    when 'number' then
      if p_value::text !~ '^-?(0|[1-9][0-9]*)$' then raise exception 'education canonical JSON requires integers' using errcode='22023'; end if;
      v_result := p_value::text;
    else v_result := p_value::text;
  end case;
  return v_result;
end;
$$;

create function app.education_uuid_array_valid(p_value jsonb) returns boolean
language plpgsql immutable set search_path = pg_catalog, app as $$
declare v_count bigint; v_unique bigint; v_valid boolean;
begin
  if p_value is null or jsonb_typeof(p_value) <> 'array' then return false; end if;
  select count(*), count(distinct value), bool_and(jsonb_typeof(value) = 'string' and value #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
    into v_count,v_unique,v_valid from jsonb_array_elements(p_value);
  return v_count > 0 and v_count = v_unique and coalesce(v_valid,false);
end;
$$;

create table app.education_package_order_terms (
  order_id uuid primary key references app.orders(id) on delete restrict on update restrict,
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict on update restrict,
  special_offer_id uuid not null references app.special_offers(id) on delete restrict on update restrict,
  terms_version text not null check (terms_version='education_package_v3'),
  quote_id text not null check (quote_id ~ '^[0-9a-f]{64}$'),
  commerce_terms_hash text not null check (commerce_terms_hash ~ '^[0-9a-f]{64}$'),
  education_duration_months smallint not null check (education_duration_months in (9,12)),
  included_membership_months smallint not null check (included_membership_months=education_duration_months),
  calendar_policy text not null check (calendar_policy='utc_clamp_v1'),
  membership_extension_policy text not null check (membership_extension_policy='append_paid_coverage_v1'),
  course_access_policy text not null check (course_access_policy='retained_purchase_access_v1'),
  channel text not null check (channel in ('web_stripe','ios_eu_stripe')),
  currency text not null check (currency='sek'),
  package_amount_cents bigint not null check (package_amount_cents>=0),
  deduction_amount_cents bigint not null check (deduction_amount_cents>=0),
  small_balance_credit_amount_cents bigint not null check (small_balance_credit_amount_cents>=0),
  payable_amount_cents bigint not null check (payable_amount_cents>=0),
  membership_component_amount_cents bigint not null check (membership_component_amount_cents>=0),
  content_component_amount_cents bigint not null check (content_component_amount_cents>=0),
  frozen_terms jsonb not null check (jsonb_typeof(frozen_terms)='object' and app.education_uuid_array_valid(frozen_terms->'ordered_course_ids')),
  accepted_at timestamptz not null,
  created_at timestamptz not null default now(),
  check (deduction_amount_cents + small_balance_credit_amount_cents <= package_amount_cents),
  check (payable_amount_cents = package_amount_cents-deduction_amount_cents-small_balance_credit_amount_cents),
  check (membership_component_amount_cents = least(13000,payable_amount_cents)),
  check (content_component_amount_cents = payable_amount_cents-membership_component_amount_cents)
);
create index education_order_terms_user_idx on app.education_package_order_terms(user_id,created_at);
create index education_order_terms_offer_idx on app.education_package_order_terms(special_offer_id,created_at);

do $$
declare v_legacy text;
begin
  select pg_get_expr(conbin,conrelid) into strict v_legacy from pg_constraint
    where conrelid='app.orders'::regclass and conname='orders_amount_positive_check';
  alter table app.orders drop constraint orders_amount_positive_check;
  execute format('alter table app.orders add constraint orders_amount_positive_check check ((%s) or coalesce((amount_cents=0 and order_type::text=''special_offer'' and metadata #>> ''{education_package_terms,terms_version}''=''education_package_v3'' and metadata #>> ''{education_package_terms,order_terms_id}''=id::text and metadata #>> ''{education_package_terms,commerce_terms_hash}'' ~ ''^[0-9a-f]{64}$''),false))',v_legacy);
end;
$$;

create function app.education_guard_order_terms() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid; v_order app.orders%rowtype; v_terms app.education_package_order_terms%rowtype;
begin
  if tg_table_name='orders' then v_id:=new.id; else v_id:=new.order_id; end if;
  select * into v_order from app.orders where id=v_id;
  select * into v_terms from app.education_package_order_terms where order_id=v_id;
  if v_order.metadata ? 'education_package_terms' or v_terms.order_id is not null then
    if v_terms.order_id is null or v_order.id is null
      or v_order.order_type::text<>'special_offer'
      or v_order.user_id is distinct from v_terms.user_id
      or v_order.special_offer_id is distinct from v_terms.special_offer_id
      or v_order.amount_cents is distinct from v_terms.payable_amount_cents
      or v_order.currency is distinct from v_terms.currency
      or v_order.metadata #>> '{education_package_terms,terms_version}' is distinct from 'education_package_v3'
      or v_order.metadata #>> '{education_package_terms,order_terms_id}' is distinct from v_id::text
      or v_order.metadata #>> '{education_package_terms,commerce_terms_hash}' is distinct from v_terms.commerce_terms_hash
      or not app.education_uuid_array_valid(v_terms.frozen_terms->'remaining_course_ids')
      or v_terms.frozen_terms #> '{accepted_quote,all_courses_owned}' is distinct from 'false'::jsonb
    then raise exception 'education order and frozen terms must agree' using errcode='23514'; end if;
  end if;
  return null;
end;
$$;
create constraint trigger education_orders_terms_pair after insert or update on app.orders
  deferrable initially deferred for each row execute function app.education_guard_order_terms();
create constraint trigger education_terms_order_pair after insert on app.education_package_order_terms
  deferrable initially deferred for each row execute function app.education_guard_order_terms();

create table app.education_membership_credits (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict on update restrict,
  order_id uuid not null references app.orders(id) on delete restrict on update restrict,
  component text not null check (component='membership'),
  kind text not null check (kind in ('grant','reversal')),
  user_sequence bigint not null check (user_sequence>0),
  months smallint,
  training_start timestamptz,
  training_end timestamptz,
  base_coverage_end timestamptz,
  credit_start timestamptz not null,
  credit_end timestamptz not null,
  reversal_of uuid references app.education_membership_credits(id) on delete restrict on update restrict,
  source_event_id varchar(255) not null unique,
  calendar_policy text not null check (calendar_policy='utc_clamp_v1'),
  created_at timestamptz not null default now(),
  unique(user_id,user_sequence),
  check ((kind='grant' and credit_end>credit_start and months is not null and months in (9,12)
          and training_start is not null and training_end is not null and training_end>training_start
          and base_coverage_end is not null and reversal_of is null)
      or (kind='reversal' and credit_end>=credit_start and months is null and training_start is null
          and training_end is null and base_coverage_end is null and reversal_of is not null))
);
create unique index education_credit_order_grant_idx on app.education_membership_credits(order_id,component) where kind='grant';
create unique index education_credit_reversal_idx on app.education_membership_credits(reversal_of) where kind='reversal';
create index education_credit_order_idx on app.education_membership_credits(order_id);
create index education_credit_source_idx on app.education_membership_credits(reversal_of) where reversal_of is not null;

create table app.membership_billing_registry (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict on update restrict,
  provider text not null check (provider in ('stripe','apple')),
  environment text not null check (environment in ('test','live')),
  provider_customer_id varchar(255),
  provider_subscription_id varchar(255),
  state text not null check (state in ('pending','unknown','active','trialing','past_due','paused','cancel_pending','manual_review','closed')),
  desired_version bigint not null default 0 check (desired_version>=0),
  confirmed_version bigint not null default 0 check (confirmed_version>=0 and confirmed_version<=desired_version),
  paid_coverage_end timestamptz,
  desired_renewal_at timestamptz,
  billing_not_before timestamptz,
  provider_confirmed_renewal_at timestamptz,
  cancel_intent boolean not null default false,
  provider_fingerprint jsonb not null default '{}' check (jsonb_typeof(provider_fingerprint)='object'),
  last_observed_at timestamptz,
  reconciliation_reason text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  closed_at timestamptz,
  check ((state='closed')=(closed_at is not null)),
  check (state not in ('active','trialing','past_due','paused','cancel_pending') or provider_subscription_id is not null)
);
create unique index membership_billing_one_open_user_idx on app.membership_billing_registry(user_id) where state<>'closed';
create unique index membership_billing_subscription_idx on app.membership_billing_registry(provider,environment,provider_subscription_id) where provider_subscription_id is not null;
create index membership_billing_user_idx on app.membership_billing_registry(user_id);

create table app.education_membership_paid_periods (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict on update restrict,
  relation_id uuid not null references app.membership_billing_registry(id) on delete restrict on update restrict,
  provider text not null check (provider='stripe'),
  environment text not null check (environment in ('test','live')),
  invoice_id varchar(255) not null,
  invoice_line_id varchar(255) not null,
  subscription_id varchar(255) not null,
  period_start timestamptz not null,
  period_end timestamptz not null check (period_end>period_start),
  amount_paid_cents bigint not null check (amount_paid_cents>0),
  currency text not null check (currency='sek'),
  evidence_digest text not null check (evidence_digest ~ '^[0-9a-f]{64}$'),
  verified_at timestamptz not null,
  created_at timestamptz not null default now(),
  unique(provider,environment,invoice_id,invoice_line_id)
);
create index education_paid_periods_user_idx on app.education_membership_paid_periods(user_id,period_end);
create index education_paid_periods_relation_idx on app.education_membership_paid_periods(relation_id);

create table app.education_membership_billing_operations (
  id uuid primary key default gen_random_uuid(),
  relation_id uuid not null references app.membership_billing_registry(id) on delete restrict on update restrict,
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict on update restrict,
  desired_version bigint not null check (desired_version>0),
  operation_kind text not null check (operation_kind in ('set_trial','set_void_pause','atomic_resume_to_trial','reconcile_only')),
  state text not null check (state in ('pending','processing','provider_confirmation_pending','confirmed','manual_review','superseded')),
  payload_version text not null check (payload_version='education_billing_v1'),
  payload jsonb not null check (jsonb_typeof(payload)='object'),
  payload_hash text not null check (payload_hash ~ '^[0-9a-f]{64}$'),
  idempotency_key varchar(255) not null unique,
  attempts integer not null default 0 check (attempts>=0),
  available_at timestamptz not null,
  lease_until timestamptz,
  claimed_version bigint,
  provider_request_id varchar(255),
  observed_result jsonb check (observed_result is null or jsonb_typeof(observed_result)='object'),
  error_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  confirmed_at timestamptz,
  unique(relation_id,desired_version,operation_kind),
  check (state<>'confirmed' or (confirmed_at is not null and (provider_request_id is not null or observed_result is not null))),
  check (state<>'processing' or lease_until is not null)
);
create index education_billing_ready_idx on app.education_membership_billing_operations(state,available_at) where state in ('pending','provider_confirmation_pending');
create index education_billing_lease_idx on app.education_membership_billing_operations(lease_until) where state='processing';
create index education_billing_user_idx on app.education_membership_billing_operations(user_id);

create table app.external_purchase_attributions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references app.auth_subjects(user_id) on delete restrict on update restrict,
  order_id uuid references app.orders(id) on delete restrict on update restrict,
  attempt_id uuid not null,
  channel text not null check (channel='ios_eu_stripe'),
  environment text not null check (environment in ('test','live')),
  context_version text not null check (context_version='education_channel_v1'),
  app_id text not null,
  build_id text not null,
  storefront text not null,
  token_ciphertext bytea not null,
  token_key_reference text not null,
  token_digest text not null check (token_digest ~ '^[0-9a-f]{64}$'),
  issued_at timestamptz not null,
  expires_at timestamptz,
  eligibility_evidence jsonb not null check (jsonb_typeof(eligibility_evidence)='object'),
  created_at timestamptz not null default now(),
  unique(environment,attempt_id),
  unique(environment,token_digest)
);
create index external_purchase_attribution_user_idx on app.external_purchase_attributions(user_id);
create index external_purchase_attribution_order_idx on app.external_purchase_attributions(order_id);

create table app.external_purchase_reports (
  id uuid primary key default gen_random_uuid(),
  attribution_id uuid not null references app.external_purchase_attributions(id) on delete restrict on update restrict,
  order_id uuid references app.orders(id) on delete restrict on update restrict,
  economic_event_key varchar(255) not null,
  event_kind text not null check (event_kind in ('purchase','renewal','refund','correction','non_purchase')),
  revision integer not null check (revision>0),
  state text not null check (state in ('pending','processing','confirmed','manual_review')),
  payload_version text not null,
  payload jsonb not null check (jsonb_typeof(payload)='object'),
  payload_hash text not null check (payload_hash ~ '^[0-9a-f]{64}$'),
  external_receipt_id varchar(255),
  attempts integer not null default 0 check (attempts>=0),
  available_at timestamptz not null,
  confirmed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique(economic_event_key,revision),
  check (state<>'confirmed' or (external_receipt_id is not null and confirmed_at is not null))
);
create index external_purchase_report_ready_idx on app.external_purchase_reports(state,available_at);
create index external_purchase_report_attribution_idx on app.external_purchase_reports(attribution_id);
create index external_purchase_report_order_idx on app.external_purchase_reports(order_id);

create function app.education_reject_history_mutation() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  raise exception 'education package history is append-only' using errcode='23514';
end;
$$;
create trigger education_order_terms_immutable before update or delete on app.education_package_order_terms
  for each row execute function app.education_reject_history_mutation();
create trigger education_credits_immutable before update or delete on app.education_membership_credits
  for each row execute function app.education_reject_history_mutation();
create trigger education_paid_periods_immutable before update or delete on app.education_membership_paid_periods
  for each row execute function app.education_reject_history_mutation();

create function app.education_guard_billing_payload() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if tg_op='DELETE' then raise exception 'education billing history cannot be deleted' using errcode='23514'; end if;
  if row(new.id,new.relation_id,new.user_id,new.desired_version,new.operation_kind,new.payload_version,new.payload,new.payload_hash,new.idempotency_key,new.created_at)
    is distinct from row(old.id,old.relation_id,old.user_id,old.desired_version,old.operation_kind,old.payload_version,old.payload,old.payload_hash,old.idempotency_key,old.created_at)
  then raise exception 'education billing payload is immutable' using errcode='23514'; end if;
  return new;
end;
$$;
create trigger education_billing_payload_immutable before update or delete on app.education_membership_billing_operations
  for each row execute function app.education_guard_billing_payload();

create or replace function app.compute_special_offer_commerce_terms_hash(
  p_special_offer_id uuid, p_teacher_id uuid, p_price_amount_cents integer, p_price_currency text
) returns text language plpgsql stable set search_path=pg_catalog,app as $$
declare v_offer app.special_offers%rowtype; v_courses jsonb; v_value text;
begin
  select * into v_offer from app.special_offers where id=p_special_offer_id;
  select coalesce(jsonb_agg(course_id::text order by position),'[]'::jsonb) into v_courses
    from app.special_offer_courses where special_offer_id=p_special_offer_id;
  if v_offer.terms_version='education_package_v3' then
    if not app.education_uuid_array_valid(v_courses) or exists (
      select 1 from app.special_offer_courses where special_offer_id=p_special_offer_id group by position having count(*)>1
    ) then raise exception 'education package course order invalid' using errcode='22023'; end if;
    v_value := app.education_canonical_json(jsonb_build_object(
      'terms_version',v_offer.terms_version,'special_offer_id',p_special_offer_id::text,'teacher_id',p_teacher_id::text,
      'offer_class',v_offer.offer_class,'course_group_id',v_offer.course_group_id::text,'generation_ordinal',v_offer.generation_ordinal,
      'ordered_course_ids',v_courses,'price_amount_cents',p_price_amount_cents,'currency',lower(btrim(p_price_currency)),
      'education_duration_months',v_offer.education_duration_months,'included_membership_months',v_offer.included_membership_months,
      'calendar_policy','utc_clamp_v1','membership_extension_policy','append_paid_coverage_v1','course_access_policy','retained_purchase_access_v1'));
  else
    v_value := jsonb_build_array('special_offer_commerce_terms_v1',p_special_offer_id::text,p_teacher_id::text,
      p_price_amount_cents,lower(btrim(p_price_currency)),v_courses)::text;
  end if;
  return encode(sha256(convert_to(v_value,'UTF8')),'hex');
end;
$$;

alter table app.education_package_order_terms owner to postgres;
alter table app.education_membership_credits owner to postgres;
alter table app.education_membership_paid_periods owner to postgres;
alter table app.membership_billing_registry owner to postgres;
alter table app.education_membership_billing_operations owner to postgres;
alter table app.external_purchase_attributions owner to postgres;
alter table app.external_purchase_reports owner to postgres;
alter table app.education_package_order_terms enable row level security;
alter table app.education_membership_credits enable row level security;
alter table app.education_membership_paid_periods enable row level security;
alter table app.membership_billing_registry enable row level security;
alter table app.education_membership_billing_operations enable row level security;
alter table app.external_purchase_attributions enable row level security;
alter table app.external_purchase_reports enable row level security;
revoke all on app.education_package_order_terms, app.education_membership_credits, app.education_membership_paid_periods,
  app.membership_billing_registry, app.education_membership_billing_operations, app.external_purchase_attributions,
  app.external_purchase_reports from public, anon, authenticated;
revoke all on function app.education_canonical_json(jsonb), app.education_uuid_array_valid(jsonb),
  app.education_reject_history_mutation(), app.education_guard_billing_payload(), app.education_guard_order_terms() from public, anon, authenticated;
