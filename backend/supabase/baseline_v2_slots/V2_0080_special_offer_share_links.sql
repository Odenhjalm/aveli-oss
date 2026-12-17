create table if not exists app.special_offer_share_links (
  id uuid primary key default gen_random_uuid(),
  token_hash text not null,
  teacher_id uuid not null
    references app.auth_subjects (user_id)
    on delete restrict,
  special_offer_id uuid not null
    references app.special_offers (id)
    on delete restrict,
  campaign_id text not null,
  active boolean not null default true,
  expires_at timestamptz not null,
  created_at timestamptz not null default now(),
  revoked_at timestamptz,

  constraint special_offer_share_links_token_hash_key
    unique (token_hash),
  constraint special_offer_share_links_token_hash_check
    check (token_hash ~ '^[0-9a-f]{64}$'),
  constraint special_offer_share_links_campaign_id_check
    check (campaign_id ~ '^[A-Za-z0-9_.:-]{1,128}$'),
  constraint special_offer_share_links_expires_after_created_check
    check (expires_at > created_at),
  constraint special_offer_share_links_active_revoked_check
    check (
      (active = true and revoked_at is null)
      or (active = false)
    )
);

create index if not exists special_offer_share_links_teacher_offer_idx
  on app.special_offer_share_links (teacher_id, special_offer_id, created_at desc);

create index if not exists special_offer_share_links_offer_active_idx
  on app.special_offer_share_links (special_offer_id, active, expires_at);

comment on table app.special_offer_share_links is
  'Backend-owned opaque share-link attribution for teacher Special Offer acquisition. Tokens are stored only as hashes and do not grant access.';

comment on column app.special_offer_share_links.token_hash is
  'SHA-256 hash of the opaque public share-link token. Raw tokens must never be stored.';

comment on column app.special_offer_share_links.teacher_id is
  'Teacher/referrer bound to the share link. Attribution is resolved server-side only.';

comment on column app.special_offer_share_links.special_offer_id is
  'Special Offer targeted by this share link. Offer ownership, price, and fulfillment remain app.special_offers authority.';

comment on column app.special_offer_share_links.campaign_id is
  'Backend-owned campaign key attached to acquisition intents; not exposed in the public URL.';
