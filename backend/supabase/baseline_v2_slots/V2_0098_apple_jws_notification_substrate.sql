create table if not exists app.apple_verified_transactions (
  id uuid not null default gen_random_uuid(),
  provider text not null default 'apple_iap',
  provider_environment text not null,
  transaction_id text not null,
  original_transaction_id text,
  web_order_line_item_id text,
  product_id text not null,
  product_key text,
  provider_mapping_id uuid,
  user_id uuid,
  app_account_token text,
  bundle_id text not null,
  transaction_type text,
  ownership_type text,
  purchase_date timestamptz,
  original_purchase_date timestamptz,
  expires_at timestamptz,
  revocation_date timestamptz,
  revocation_reason text,
  signed_transaction_jws_hash text not null,
  decoded_transaction jsonb not null default '{}'::jsonb,
  verification_source text not null default 'storekit2_signed_transaction_jws',
  verification_status text not null default 'verified',
  received_at timestamptz not null default now(),
  verified_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint apple_verified_transactions_pkey primary key (id),

  constraint apple_verified_transactions_provider_check
    check (provider = 'apple_iap'),

  constraint apple_verified_transactions_provider_environment_check
    check (provider_environment in ('sandbox', 'production')),

  constraint apple_verified_transactions_transaction_id_check
    check (btrim(transaction_id) <> ''),

  constraint apple_verified_transactions_original_transaction_id_check
    check (
      original_transaction_id is null
      or btrim(original_transaction_id) <> ''
    ),

  constraint apple_verified_transactions_product_id_check
    check (btrim(product_id) <> ''),

  constraint apple_verified_transactions_bundle_id_check
    check (btrim(bundle_id) <> ''),

  constraint apple_verified_transactions_jws_hash_check
    check (signed_transaction_jws_hash ~ '^[0-9a-f]{64}$'),

  constraint apple_verified_transactions_decoded_transaction_object_check
    check (jsonb_typeof(decoded_transaction) = 'object'),

  constraint apple_verified_transactions_verification_source_check
    check (
      verification_source in (
        'storekit2_signed_transaction_jws',
        'app_store_server_notification',
        'app_store_server_api'
      )
    ),

  constraint apple_verified_transactions_verification_status_check
    check (verification_status in ('verified', 'replayed', 'rejected')),

  constraint apple_verified_transactions_product_key_fkey
    foreign key (product_key)
    references app.commerce_products (product_key)
    on delete restrict,

  constraint apple_verified_transactions_provider_mapping_id_fkey
    foreign key (provider_mapping_id)
    references app.commerce_provider_product_mappings (id)
    on delete restrict,

  constraint apple_verified_transactions_user_id_fkey
    foreign key (user_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint apple_verified_transactions_environment_transaction_key
    unique (provider_environment, transaction_id)
);

comment on table app.apple_verified_transactions is
  'Backend-owned Apple StoreKit 2 signed transaction evidence. These rows are verification evidence only and do not grant access.';

comment on column app.apple_verified_transactions.signed_transaction_jws_hash is
  'SHA-256 hash of the raw signed transaction JWS. The raw JWS is intentionally not stored here.';

create index if not exists apple_verified_transactions_original_idx
  on app.apple_verified_transactions (
    provider_environment,
    original_transaction_id
  )
  where original_transaction_id is not null;

create index if not exists apple_verified_transactions_product_idx
  on app.apple_verified_transactions (
    provider_environment,
    product_id,
    product_key
  );

create index if not exists apple_verified_transactions_user_idx
  on app.apple_verified_transactions (user_id)
  where user_id is not null;

create table if not exists app.apple_app_store_notifications (
  id uuid not null default gen_random_uuid(),
  provider text not null default 'apple_iap',
  provider_environment text not null,
  notification_uuid text not null,
  notification_type text not null,
  subtype text,
  version text,
  signed_date timestamptz,
  bundle_id text not null,
  app_apple_id text,
  bundle_version text,
  transaction_id text,
  original_transaction_id text,
  product_id text,
  product_key text,
  provider_mapping_id uuid,
  apple_verified_transaction_id uuid,
  signed_payload_hash text not null,
  signed_transaction_jws_hash text,
  signed_renewal_info_jws_hash text,
  decoded_payload jsonb not null default '{}'::jsonb,
  processing_status text not null default 'stored',
  last_error text,
  received_at timestamptz not null default now(),
  processed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint apple_app_store_notifications_pkey primary key (id),

  constraint apple_app_store_notifications_provider_check
    check (provider = 'apple_iap'),

  constraint apple_app_store_notifications_provider_environment_check
    check (provider_environment in ('sandbox', 'production')),

  constraint apple_app_store_notifications_notification_uuid_check
    check (btrim(notification_uuid) <> ''),

  constraint apple_app_store_notifications_notification_type_check
    check (btrim(notification_type) <> ''),

  constraint apple_app_store_notifications_bundle_id_check
    check (btrim(bundle_id) <> ''),

  constraint apple_app_store_notifications_signed_payload_hash_check
    check (signed_payload_hash ~ '^[0-9a-f]{64}$'),

  constraint apple_app_store_notifications_transaction_jws_hash_check
    check (
      signed_transaction_jws_hash is null
      or signed_transaction_jws_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint apple_app_store_notifications_renewal_jws_hash_check
    check (
      signed_renewal_info_jws_hash is null
      or signed_renewal_info_jws_hash ~ '^[0-9a-f]{64}$'
    ),

  constraint apple_app_store_notifications_decoded_payload_object_check
    check (jsonb_typeof(decoded_payload) = 'object'),

  constraint apple_app_store_notifications_processing_status_check
    check (processing_status in ('stored', 'replayed', 'ignored', 'failed')),

  constraint apple_app_store_notifications_product_key_fkey
    foreign key (product_key)
    references app.commerce_products (product_key)
    on delete restrict,

  constraint apple_app_store_notifications_provider_mapping_id_fkey
    foreign key (provider_mapping_id)
    references app.commerce_provider_product_mappings (id)
    on delete restrict,

  constraint apple_app_store_notifications_verified_transaction_id_fkey
    foreign key (apple_verified_transaction_id)
    references app.apple_verified_transactions (id)
    on delete restrict,

  constraint apple_app_store_notifications_environment_uuid_key
    unique (provider_environment, notification_uuid)
);

comment on table app.apple_app_store_notifications is
  'Backend-owned App Store Server Notifications V2 evidence ledger. Rows are notification evidence only and do not grant, revoke, or settle entitlements.';

comment on column app.apple_app_store_notifications.signed_payload_hash is
  'SHA-256 hash of the raw App Store Server Notifications V2 signedPayload. The raw signedPayload is intentionally not stored here.';

create index if not exists apple_app_store_notifications_transaction_idx
  on app.apple_app_store_notifications (
    provider_environment,
    transaction_id
  )
  where transaction_id is not null;

create index if not exists apple_app_store_notifications_original_idx
  on app.apple_app_store_notifications (
    provider_environment,
    original_transaction_id
  )
  where original_transaction_id is not null;

create index if not exists apple_app_store_notifications_type_idx
  on app.apple_app_store_notifications (
    provider_environment,
    notification_type,
    subtype,
    received_at
  );
