-- Synthetic store product identifiers are reserved for test transactions.

create table if not exists app.commerce_products (
  product_key text not null,
  product_type text not null,
  target_kind text not null,
  target_id uuid,
  membership_interval text,
  version_hash text,
  active boolean not null default true,
  sellable boolean not null default false,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint commerce_products_pkey primary key (product_key),

  constraint commerce_products_product_key_not_blank_check
    check (btrim(product_key) <> ''),

  constraint commerce_products_product_type_check
    check (
      product_type in (
        'membership_subscription',
        'course_purchase',
        'special_offer_purchase',
        'bundle_purchase'
      )
    ),

  constraint commerce_products_target_kind_check
    check (target_kind in ('membership', 'course', 'special_offer', 'bundle')),

  constraint commerce_products_type_target_kind_check
    check (
      (
        product_type = 'membership_subscription'
        and target_kind = 'membership'
        and target_id is null
        and membership_interval in ('month', 'year')
      )
      or (
        product_type = 'course_purchase'
        and target_kind = 'course'
        and target_id is not null
        and membership_interval is null
      )
      or (
        product_type = 'special_offer_purchase'
        and target_kind = 'special_offer'
        and target_id is not null
        and membership_interval is null
      )
      or (
        product_type = 'bundle_purchase'
        and target_kind = 'bundle'
        and target_id is not null
        and membership_interval is null
      )
    ),

  constraint commerce_products_version_hash_check
    check (
      version_hash is null
      or version_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint commerce_products_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

comment on table app.commerce_products is
  'Backend-owned canonical commerce product catalog substrate. Product keys are purchase identity only and do not grant membership or course access.';

comment on column app.commerce_products.product_key is
  'Canonical Aveli purchase product key, such as membership:month, course:{course_id}:purchase, special_offer:{special_offer_id}:purchase, or bundle:{bundle_id}:purchase.';

comment on column app.commerce_products.version_hash is
  'Optional content/version binding, used primarily for prepared Special Offer state hashes. It is settlement evidence, not access authority.';

create index if not exists commerce_products_type_active_idx
  on app.commerce_products (product_type, active, sellable);

create index if not exists commerce_products_target_idx
  on app.commerce_products (target_kind, target_id)
  where target_id is not null;

create table if not exists app.commerce_provider_product_mappings (
  id uuid not null default gen_random_uuid(),
  product_key text not null,
  provider text not null,
  provider_environment text not null,
  platform text not null,
  provider_product_id text not null,
  provider_price_id text,
  store_product_type text not null,
  amount_cents integer,
  currency text,
  version_hash text,
  active boolean not null default false,
  sellable boolean not null default false,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint commerce_provider_product_mappings_pkey primary key (id),

  constraint commerce_provider_product_mappings_product_key_fkey
    foreign key (product_key)
    references app.commerce_products (product_key)
    on delete restrict,

  constraint commerce_provider_product_mappings_provider_check
    check (provider in ('stripe', 'apple_iap', 'google_play_billing')),

  constraint commerce_provider_product_mappings_provider_environment_check
    check (provider_environment in ('test', 'live', 'sandbox', 'production')),

  constraint commerce_provider_product_mappings_platform_check
    check (platform in ('web', 'ios', 'android')),

  constraint commerce_provider_product_mappings_provider_product_id_check
    check (btrim(provider_product_id) <> ''),

  constraint commerce_provider_product_mappings_provider_price_id_check
    check (provider_price_id is null or btrim(provider_price_id) <> ''),

  constraint commerce_provider_product_mappings_store_product_type_check
    check (
      store_product_type in (
        'stripe_price',
        'auto_renewable_subscription',
        'non_consumable'
      )
    ),

  constraint commerce_provider_product_mappings_amount_positive_check
    check (amount_cents is null or amount_cents > 0),

  constraint commerce_provider_product_mappings_currency_check
    check (
      currency is null
      or (
        currency = lower(currency)
        and char_length(currency) = 3
        and currency ~ '^[a-z]{3}$'
      )
    ),

  constraint commerce_provider_product_mappings_version_hash_check
    check (
      version_hash is null
      or version_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint commerce_provider_product_mappings_metadata_object_check
    check (jsonb_typeof(metadata) = 'object')
);

comment on table app.commerce_provider_product_mappings is
  'Provider-specific product and price mapping evidence. Provider ids map to product keys but do not grant access.';

comment on column app.commerce_provider_product_mappings.provider_price_id is
  'Provider price id where applicable. StoreKit non-consumables and subscriptions use provider_product_id with provider_price_id null.';

create unique index if not exists commerce_provider_product_active_identity_key
  on app.commerce_provider_product_mappings (
    provider,
    provider_environment,
    provider_product_id,
    coalesce(provider_price_id, '')
  )
  where active is true;

create unique index if not exists commerce_provider_product_active_product_platform_key
  on app.commerce_provider_product_mappings (
    product_key,
    provider,
    provider_environment,
    platform
  )
  where active is true;

create index if not exists commerce_provider_product_mappings_product_idx
  on app.commerce_provider_product_mappings (
    product_key,
    provider,
    provider_environment,
    active
  );

create index if not exists commerce_provider_product_mappings_lookup_idx
  on app.commerce_provider_product_mappings (
    provider,
    provider_environment,
    provider_product_id,
    provider_price_id
  );

create table if not exists app.purchase_settlement_events (
  id uuid not null default gen_random_uuid(),
  idempotency_key text not null,
  provider text not null,
  provider_environment text not null,
  provider_event_id text not null,
  provider_transaction_id text not null,
  provider_original_transaction_id text,
  product_key text not null,
  user_id uuid not null,
  platform text not null,
  event_type text not null,
  event_timestamp timestamptz not null,
  raw_payload_reference text not null,
  fingerprint_hash text not null,
  canonical_event jsonb not null default '{}'::jsonb,
  settlement_result jsonb,
  status text not null default 'received',
  order_id uuid,
  payment_id uuid,
  provider_mapping_id uuid,
  last_error text,
  attempt_count integer not null default 0,
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint purchase_settlement_events_pkey primary key (id),

  constraint purchase_settlement_events_idempotency_key_key
    unique (idempotency_key),

  constraint purchase_settlement_events_provider_event_key
    unique (provider, provider_environment, provider_event_id),

  constraint purchase_settlement_events_order_id_fkey
    foreign key (order_id)
    references app.orders (id)
    on delete restrict,

  constraint purchase_settlement_events_payment_id_fkey
    foreign key (payment_id)
    references app.payments (id)
    on delete restrict,

  constraint purchase_settlement_events_provider_mapping_id_fkey
    foreign key (provider_mapping_id)
    references app.commerce_provider_product_mappings (id)
    on delete restrict,

  constraint purchase_settlement_events_product_key_fkey
    foreign key (product_key)
    references app.commerce_products (product_key)
    on delete restrict,

  constraint purchase_settlement_events_user_id_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint purchase_settlement_events_provider_check
    check (provider in ('stripe', 'apple_iap', 'google_play_billing')),

  constraint purchase_settlement_events_provider_environment_check
    check (provider_environment in ('test', 'live', 'sandbox', 'production')),

  constraint purchase_settlement_events_platform_check
    check (platform in ('web', 'ios', 'android')),

  constraint purchase_settlement_events_event_type_check
    check (
      event_type in (
        'purchase',
        'restore',
        'renewal',
        'cancellation',
        'refund',
        'revoke'
      )
    ),

  constraint purchase_settlement_events_status_check
    check (
      status in (
        'received',
        'verified',
        'normalized',
        'settlement_blocked',
        'payment_recorded',
        'projected_membership',
        'projected_enrollment',
        'settled',
        'replayed',
        'collision',
        'failed',
        'revoked',
        'expired',
        'ignored_observational'
      )
    ),

  constraint purchase_settlement_events_text_not_blank_check
    check (
      btrim(idempotency_key) <> ''
      and btrim(provider_event_id) <> ''
      and btrim(provider_transaction_id) <> ''
      and btrim(product_key) <> ''
      and btrim(raw_payload_reference) <> ''
    ),

  constraint purchase_settlement_events_original_transaction_check
    check (
      provider_original_transaction_id is null
      or btrim(provider_original_transaction_id) <> ''
    ),

  constraint purchase_settlement_events_fingerprint_hash_check
    check (fingerprint_hash ~ '^[0-9a-f]{64}$'),

  constraint purchase_settlement_events_canonical_event_object_check
    check (jsonb_typeof(canonical_event) = 'object'),

  constraint purchase_settlement_events_result_object_check
    check (
      settlement_result is null
      or jsonb_typeof(settlement_result) = 'object'
    ),

  constraint purchase_settlement_events_attempt_count_check
    check (attempt_count >= 0)
);

comment on table app.purchase_settlement_events is
  'Provider-neutral purchase settlement ledger. This is idempotency and settlement workflow evidence only; app.orders, app.payments, app.memberships, and app.course_enrollments remain authority.';

create index if not exists purchase_settlement_events_provider_idx
  on app.purchase_settlement_events (
    provider,
    provider_environment,
    provider_event_id
  );

create index if not exists purchase_settlement_events_order_idx
  on app.purchase_settlement_events (order_id)
  where order_id is not null;

create index if not exists purchase_settlement_events_payment_idx
  on app.purchase_settlement_events (payment_id)
  where payment_id is not null;

create table if not exists app.native_purchase_contexts (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null,
  product_key text not null,
  provider text not null,
  provider_environment text not null,
  platform text not null,
  provider_product_id text not null,
  provider_price_id text,
  provider_mapping_id uuid,
  app_account_token text,
  order_id uuid,
  status text not null default 'prepared',
  metadata jsonb not null default '{}'::jsonb,
  expires_at timestamptz not null default (now() + interval '30 minutes'),
  consumed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint native_purchase_contexts_pkey primary key (id),

  constraint native_purchase_contexts_user_id_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint native_purchase_contexts_product_key_fkey
    foreign key (product_key)
    references app.commerce_products (product_key)
    on delete restrict,

  constraint native_purchase_contexts_provider_mapping_id_fkey
    foreign key (provider_mapping_id)
    references app.commerce_provider_product_mappings (id)
    on delete restrict,

  constraint native_purchase_contexts_order_id_fkey
    foreign key (order_id)
    references app.orders (id)
    on delete restrict,

  constraint native_purchase_contexts_provider_check
    check (provider in ('stripe', 'apple_iap', 'google_play_billing')),

  constraint native_purchase_contexts_provider_environment_check
    check (provider_environment in ('test', 'live', 'sandbox', 'production')),

  constraint native_purchase_contexts_platform_check
    check (platform in ('web', 'ios', 'android')),

  constraint native_purchase_contexts_status_check
    check (status in ('prepared', 'consumed', 'expired', 'canceled')),

  constraint native_purchase_contexts_provider_product_id_check
    check (btrim(provider_product_id) <> ''),

  constraint native_purchase_contexts_provider_price_id_check
    check (provider_price_id is null or btrim(provider_price_id) <> ''),

  constraint native_purchase_contexts_app_account_token_check
    check (app_account_token is null or btrim(app_account_token) <> ''),

  constraint native_purchase_contexts_metadata_object_check
    check (jsonb_typeof(metadata) = 'object'),

  constraint native_purchase_contexts_consumed_at_check
    check (
      (status = 'consumed' and consumed_at is not null)
      or (status <> 'consumed')
    )
);

comment on table app.native_purchase_contexts is
  'Prepared native purchase context substrate only. No route behavior or StoreKit UI is activated by this table.';

create index if not exists native_purchase_contexts_user_status_idx
  on app.native_purchase_contexts (user_id, status, expires_at desc, created_at desc);

create index if not exists native_purchase_contexts_product_idx
  on app.native_purchase_contexts (product_key, provider, provider_environment);

alter table app.orders
  add column if not exists provider text,
  add column if not exists provider_checkout_id text,
  add column if not exists provider_payment_reference text,
  add column if not exists provider_subscription_id text,
  add column if not exists provider_customer_id text,
  add column if not exists provider_environment text,
  add column if not exists product_key text,
  add column if not exists provider_mapping_id uuid,
  add column if not exists purchase_context_id uuid;

alter table app.payments
  add column if not exists provider_environment text,
  add column if not exists provider_event_id text,
  add column if not exists product_key text,
  add column if not exists provider_mapping_id uuid,
  add column if not exists purchase_settlement_event_id uuid;

do $$
begin
  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.orders'::regclass
       and conname = 'orders_provider_supported_check'
  ) then
    alter table app.orders
      add constraint orders_provider_supported_check
      check (
        provider is null
        or provider in ('stripe', 'apple_iap', 'google_play_billing')
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.orders'::regclass
       and conname = 'orders_provider_environment_check'
  ) then
    alter table app.orders
      add constraint orders_provider_environment_check
      check (
        provider_environment is null
        or provider_environment in ('test', 'live', 'sandbox', 'production')
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.orders'::regclass
       and conname = 'orders_product_key_fkey'
  ) then
    alter table app.orders
      add constraint orders_product_key_fkey
      foreign key (product_key)
      references app.commerce_products (product_key)
      on delete restrict;
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.orders'::regclass
       and conname = 'orders_provider_mapping_id_fkey'
  ) then
    alter table app.orders
      add constraint orders_provider_mapping_id_fkey
      foreign key (provider_mapping_id)
      references app.commerce_provider_product_mappings (id)
      on delete restrict;
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.orders'::regclass
       and conname = 'orders_purchase_context_id_fkey'
  ) then
    alter table app.orders
      add constraint orders_purchase_context_id_fkey
      foreign key (purchase_context_id)
      references app.native_purchase_contexts (id)
      on delete restrict;
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.payments'::regclass
       and conname = 'payments_provider_environment_check'
  ) then
    alter table app.payments
      add constraint payments_provider_environment_check
      check (
        provider_environment is null
        or provider_environment in ('test', 'live', 'sandbox', 'production')
      );
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.payments'::regclass
       and conname = 'payments_product_key_fkey'
  ) then
    alter table app.payments
      add constraint payments_product_key_fkey
      foreign key (product_key)
      references app.commerce_products (product_key)
      on delete restrict;
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.payments'::regclass
       and conname = 'payments_provider_mapping_id_fkey'
  ) then
    alter table app.payments
      add constraint payments_provider_mapping_id_fkey
      foreign key (provider_mapping_id)
      references app.commerce_provider_product_mappings (id)
      on delete restrict;
  end if;

  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.payments'::regclass
       and conname = 'payments_purchase_settlement_event_id_fkey'
  ) then
    alter table app.payments
      add constraint payments_purchase_settlement_event_id_fkey
      foreign key (purchase_settlement_event_id)
      references app.purchase_settlement_events (id)
      on delete restrict;
  end if;
end $$;

create index if not exists orders_provider_identity_idx
  on app.orders (
    provider,
    provider_environment,
    provider_checkout_id,
    provider_payment_reference,
    provider_subscription_id
  );

create index if not exists orders_product_key_idx
  on app.orders (product_key)
  where product_key is not null;

create index if not exists payments_provider_event_idx
  on app.payments (
    provider,
    provider_environment,
    provider_event_id,
    provider_reference
  );

create index if not exists payments_product_key_idx
  on app.payments (product_key)
  where product_key is not null;

insert into app.commerce_products (
  product_key,
  product_type,
  target_kind,
  membership_interval,
  active,
  sellable,
  metadata
)
values
  (
    'membership:month',
    'membership_subscription',
    'membership',
    'month',
    true,
    true,
    '{"seed_source":"storekit_option_b_substrate"}'::jsonb
  ),
  (
    'membership:year',
    'membership_subscription',
    'membership',
    'year',
    true,
    true,
    '{"seed_source":"storekit_option_b_substrate"}'::jsonb
  )
on conflict (product_key) do nothing;

insert into app.commerce_provider_product_mappings (
  product_key,
  provider,
  provider_environment,
  platform,
  provider_product_id,
  provider_price_id,
  store_product_type,
  active,
  sellable,
  metadata
)
values
  (
    'membership:month',
    'apple_iap',
    'sandbox',
    'ios',
    'org.example.membership.monthly',
    null,
    'auto_renewable_subscription',
    true,
    true,
    '{"seed_source":"synthetic_store_product_id"}'::jsonb
  ),
  (
    'membership:month',
    'apple_iap',
    'production',
    'ios',
    'org.example.membership.monthly',
    null,
    'auto_renewable_subscription',
    true,
    true,
    '{"seed_source":"synthetic_store_product_id"}'::jsonb
  ),
  (
    'membership:year',
    'apple_iap',
    'sandbox',
    'ios',
    'org.example.membership.annual',
    null,
    'auto_renewable_subscription',
    true,
    true,
    '{"seed_source":"synthetic_store_product_id"}'::jsonb
  ),
  (
    'membership:year',
    'apple_iap',
    'production',
    'ios',
    'org.example.membership.annual',
    null,
    'auto_renewable_subscription',
    true,
    true,
    '{"seed_source":"synthetic_store_product_id"}'::jsonb
  )
on conflict do nothing;

insert into app.commerce_products (
  product_key,
  product_type,
  target_kind,
  target_id,
  active,
  sellable,
  metadata
)
select
  'course:' || c.id::text || ':purchase',
  'course_purchase',
  'course',
  c.id,
  true,
  c.sellable,
  jsonb_build_object('seed_source', 'existing_course_row')
from app.courses as c
where c.stripe_product_id is not null
  and btrim(c.stripe_product_id) <> ''
  and c.active_stripe_price_id is not null
  and btrim(c.active_stripe_price_id) <> ''
on conflict (product_key) do nothing;

insert into app.commerce_products (
  product_key,
  product_type,
  target_kind,
  target_id,
  version_hash,
  active,
  sellable,
  metadata
)
select
  'special_offer:' || so.id::text || ':purchase',
  'special_offer_purchase',
  'special_offer',
  so.id,
  so.prepared_state_hash,
  so.lifecycle_status = 'active',
  so.sellable,
  jsonb_build_object('seed_source', 'existing_special_offer_row')
from app.special_offers as so
where so.stripe_product_id is not null
  and btrim(so.stripe_product_id) <> ''
  and so.active_stripe_price_id is not null
  and btrim(so.active_stripe_price_id) <> ''
on conflict (product_key) do nothing;

insert into app.commerce_products (
  product_key,
  product_type,
  target_kind,
  target_id,
  active,
  sellable,
  metadata
)
select
  'bundle:' || cb.id::text || ':purchase',
  'bundle_purchase',
  'bundle',
  cb.id,
  true,
  cb.sellable,
  jsonb_build_object('seed_source', 'existing_bundle_row')
from app.course_bundles as cb
where cb.stripe_product_id is not null
  and btrim(cb.stripe_product_id) <> ''
  and cb.active_stripe_price_id is not null
  and btrim(cb.active_stripe_price_id) <> ''
on conflict (product_key) do nothing;

update app.orders
set provider = coalesce(provider, 'stripe'),
    provider_checkout_id = coalesce(provider_checkout_id, stripe_checkout_id),
    provider_payment_reference = coalesce(provider_payment_reference, stripe_payment_intent),
    provider_subscription_id = coalesce(provider_subscription_id, stripe_subscription_id),
    provider_customer_id = coalesce(provider_customer_id, stripe_customer_id),
    provider_environment = coalesce(
      provider_environment,
      case
        when nullif(metadata ->> 'stripe_mode', '') in ('test', 'live')
          then metadata ->> 'stripe_mode'
        else null
      end
    ),
    product_key = coalesce(
      product_key,
      (
        select cp.product_key
        from app.commerce_products as cp
        where cp.product_key = nullif(app.orders.metadata ->> 'product_key', '')
        limit 1
      ),
      (
        select cp.product_key
        from app.commerce_products as cp
        where cp.product_key = case
          when app.orders.order_type::text = 'one_off'
               and app.orders.course_id is not null
            then 'course:' || app.orders.course_id::text || ':purchase'
          when app.orders.order_type::text = 'bundle'
               and app.orders.bundle_id is not null
            then 'bundle:' || app.orders.bundle_id::text || ':purchase'
          when app.orders.order_type::text = 'special_offer'
               and app.orders.special_offer_id is not null
            then 'special_offer:' || app.orders.special_offer_id::text || ':purchase'
          else null
        end
        limit 1
      )
    )
where (
    stripe_checkout_id is not null
    or stripe_payment_intent is not null
    or stripe_subscription_id is not null
    or stripe_customer_id is not null
    or metadata ? 'product_key'
  )
  and provider is null;

update app.payments as p
set provider_environment = coalesce(
      p.provider_environment,
      case
        when nullif(p.metadata ->> 'stripe_mode', '') in ('test', 'live')
          then p.metadata ->> 'stripe_mode'
        else null
      end,
      case
        when nullif(o.metadata ->> 'stripe_mode', '') in ('test', 'live')
          then o.metadata ->> 'stripe_mode'
        else null
      end
    ),
    provider_event_id = coalesce(
      p.provider_event_id,
      nullif(p.metadata ->> 'provider_event_id', ''),
      nullif(p.raw_payload ->> 'event_id', '')
    ),
    product_key = coalesce(
      p.product_key,
      (
        select cp.product_key
        from app.commerce_products as cp
        where cp.product_key = nullif(p.metadata ->> 'product_key', '')
        limit 1
      ),
      (
        select cp.product_key
        from app.commerce_products as cp
        where cp.product_key = nullif(o.product_key, '')
        limit 1
      ),
      (
        select cp.product_key
        from app.commerce_products as cp
        where cp.product_key = nullif(o.metadata ->> 'product_key', '')
        limit 1
      )
    )
from app.orders as o
where p.order_id = o.id;
