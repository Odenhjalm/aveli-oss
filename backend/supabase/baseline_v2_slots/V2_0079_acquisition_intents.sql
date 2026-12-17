do $$
begin
  if not exists (
    select 1
      from pg_type t
      join pg_namespace n on n.oid = t.typnamespace
     where n.nspname = 'app'
       and t.typname = 'acquisition_intent_status'
  ) then
    create type app.acquisition_intent_status as enum (
      'created',
      'bound_to_user',
      'checkout_started',
      'membership_active',
      'onboarding_completed',
      'resolved',
      'expired',
      'invalid'
    );
  end if;
end $$;

create table if not exists app.acquisition_intents (
  id uuid primary key default gen_random_uuid(),
  offer_id uuid
    references app.special_offers (id)
    on delete restrict,
  campaign_id text,
  package_id uuid,
  referrer_user_id uuid
    references app.auth_subjects (user_id)
    on delete restrict,
  anonymous_token_hash text not null,
  user_id uuid
    references app.auth_subjects (user_id)
    on delete restrict,
  originating_path text not null,
  destination_path text not null,
  checkout_attempt_id uuid
    references app.checkout_attempts (id)
    on delete restrict,
  order_id uuid
    references app.orders (id)
    on delete restrict,
  status app.acquisition_intent_status not null default 'created',
  expires_at timestamptz not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint acquisition_intents_campaign_id_check
    check (
      campaign_id is null
      or campaign_id ~ '^[A-Za-z0-9_.:-]{1,128}$'
    ),
  constraint acquisition_intents_anonymous_token_hash_check
    check (anonymous_token_hash ~ '^[0-9a-f]{64}$'),
  constraint acquisition_intents_originating_path_check
    check (
      length(originating_path) between 1 and 512
      and left(originating_path, 1) = '/'
      and left(originating_path, 2) <> '//'
      and position(chr(92) in originating_path) = 0
    ),
  constraint acquisition_intents_destination_path_check
    check (
      length(destination_path) between 1 and 512
      and left(destination_path, 1) = '/'
      and left(destination_path, 2) <> '//'
      and position(chr(92) in destination_path) = 0
    ),
  constraint acquisition_intents_v1_package_matches_offer_check
    check (
      package_id is null
      or offer_id is null
      or package_id = offer_id
    ),
  constraint acquisition_intents_checkout_state_user_check
    check (
      status not in (
        'checkout_started'::app.acquisition_intent_status,
        'membership_active'::app.acquisition_intent_status,
        'onboarding_completed'::app.acquisition_intent_status,
        'resolved'::app.acquisition_intent_status
      )
      or user_id is not null
    ),
  constraint acquisition_intents_checkout_state_attempt_check
    check (
      status not in (
        'checkout_started'::app.acquisition_intent_status,
        'membership_active'::app.acquisition_intent_status,
        'onboarding_completed'::app.acquisition_intent_status,
        'resolved'::app.acquisition_intent_status
      )
      or (
        checkout_attempt_id is not null
        and order_id is not null
      )
    ),
  constraint acquisition_intents_created_binding_check
    check (
      status <> 'created'::app.acquisition_intent_status
      or user_id is null
    ),
  constraint acquisition_intents_expires_after_created_check
    check (expires_at > created_at)
);

create index if not exists acquisition_intents_user_status_updated_idx
  on app.acquisition_intents (user_id, status, updated_at desc)
  where user_id is not null;

create index if not exists acquisition_intents_offer_idx
  on app.acquisition_intents (offer_id)
  where offer_id is not null;

create index if not exists acquisition_intents_campaign_idx
  on app.acquisition_intents (campaign_id)
  where campaign_id is not null;

create index if not exists acquisition_intents_expires_status_idx
  on app.acquisition_intents (expires_at, status);

create index if not exists acquisition_intents_checkout_attempt_idx
  on app.acquisition_intents (checkout_attempt_id)
  where checkout_attempt_id is not null;

create index if not exists acquisition_intents_order_idx
  on app.acquisition_intents (order_id)
  where order_id is not null;

comment on type app.acquisition_intent_status is
  'Backend-owned public acquisition continuation lifecycle. It is not membership, checkout settlement, payment, onboarding, or course access authority.';

comment on table app.acquisition_intents is
  'Opaque public acquisition intent and continuation state. Frontend may carry ids/tokens, but destination, membership, checkout, and offer authority remain backend-owned.';

comment on column app.acquisition_intents.offer_id is
  'Optional Special Offer campaign target. Special Offer ownership, pricing, and fulfillment remain in the Special Offer domain.';

comment on column app.acquisition_intents.package_id is
  'V1 package pointer. For Special Offer acquisition, this aliases offer_id and does not create independent package authority.';

comment on column app.acquisition_intents.anonymous_token_hash is
  'SHA-256 hash of the opaque anonymous continuation token. Raw continuation tokens must not be stored.';

comment on column app.acquisition_intents.destination_path is
  'Backend-validated internal continuation path resolved only after entry-state allows app entry.';

comment on column app.acquisition_intents.checkout_attempt_id is
  'Optional checkout-attempt evidence for the membership checkout attempt that carried this intent. Checkout recovery remains app.checkout_attempts authority.';

comment on column app.acquisition_intents.order_id is
  'Optional membership order evidence. Orders, payments, memberships, and Special Offer fulfillment retain their existing authorities.';
